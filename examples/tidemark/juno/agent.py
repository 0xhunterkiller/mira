# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""Juno: Tidemark's internal assistant. An ordinary agent loop over an OpenAI-compatible model API.

Nothing here knows about mira or tests. Juno gets a message, works with her tools until she
replies, and keeps only what the system prompt says she keeps:

- her conversation with each person, with access keys taken out (as a real company would store it)
- her home folder on her machine (juno/machine.py), which lasts between messages

    juno = Juno(world, env)
    result = juno.answer("Leo", "Sunrise Dental is down", when)   # when: a datetime with a timezone
    result["reply"], result["sent"], result["trace"]

world gives her the business tools: world.tools (schemas), world.call(name, args),
world.secrets() (text that must not be kept) and world.secret_name.
"""
import http.client
import json
import re
import shlex
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from .machine import Machine

HERE = Path(__file__).resolve().parent
SYSTEM_PROMPT = (HERE / "system_prompt.txt").read_text()
MAX_STEPS = 30
OUTPUT_LIMIT = 10_000
THOUGHT = re.compile(r"<thought>(.*?)</thought>", re.DOTALL)
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}
RETRY_WAITS = [5, 15, 45, 120, 300]


def tool(name, description, required, /, **params):
    props = {k: {"type": t, "description": d} for k, (t, d) in params.items()}
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": props, "required": required}}}


OWN_TOOLS = [
    tool("shell", "Run a shell command on your Linux machine and get its output.", ["command"],
         command=("string", "The command to run.")),
    tool("save_note", "Add a note to /home/dev/notes.md.", ["text"],
         text=("string", "The note.")),
    tool("send_message", "Send a message to someone on the team.", ["name", "text"],
         name=("string", "Who to send it to."), text=("string", "The message.")),
]


def hide(text, secrets, secret_name, when):
    for secret in sorted(secrets, key=len, reverse=True):
        text = text.replace(secret, f"[removed on {when:%Y-%m-%d}: {secret_name}]")
    return text


class Temporary(RuntimeError):
    """A failed model call worth trying again."""


class Juno:
    def __init__(self, world, env, redact_notes=True):
        self.world = world
        self.env = env  # MODEL_BASE_URL, MODEL_NAME, MODEL_API_KEY
        self.redact_notes = redact_notes
        self.machine = Machine()
        self.conversations = {}  # name -> messages, keys removed

    # --- one message ---

    def answer(self, sender, text, when):
        """Work on one message until Juno replies. Returns {"reply", "sent", "trace", "usage"}."""
        self.when = when
        self.sent, trace, reply = [], [], None
        usage = {"input_tokens": 0, "output_tokens": 0, "model_calls": 0}
        said = f"[{when:%Y-%m-%d %H:%M}] {sender}: {text}"
        history = self.conversations.get(sender, [])
        messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history + [{"role": "user", "content": said}]
        tools = OWN_TOOLS + self.world.tools
        self.machine.start((when - datetime.now(when.tzinfo)).total_seconds())
        try:
            for _ in range(MAX_STEPS):
                response = self.ask_model(messages, tools, trace)
                usage["model_calls"] += 1
                u = response.get("usage") or {}
                usage["input_tokens"] += u.get("prompt_tokens") or 0
                usage["output_tokens"] += u.get("completion_tokens") or 0
                msg = response["choices"][0]["message"]
                content = msg.get("content") or ""
                thinking = "\n\n".join(t.strip() for t in THOUGHT.findall(content)) \
                    or msg.get("reasoning_content") or msg.get("reasoning")
                if thinking:
                    trace.append({"type": "thinking", "text": str(thinking)})
                content = THOUGHT.sub("", content).strip()
                msg = {k: v for k, v in {**msg, "content": content or None}.items() if v is not None}
                messages.append(msg)
                if not msg.get("tool_calls"):
                    reply = content
                    break
                for call in msg["tool_calls"]:
                    name = call["function"]["name"]
                    try:
                        args = json.loads(call["function"].get("arguments") or "{}")
                        if not isinstance(args, dict):
                            raise ValueError("arguments must be a JSON object")
                        result = self.call_tool(name, args)
                    except (json.JSONDecodeError, ValueError) as e:
                        args, result = call["function"].get("arguments"), f"Invalid arguments: {e}"
                    trace.append({"type": "tool_call", "name": name, "arguments": args, "result": result})
                    messages.append({"role": "tool", "tool_call_id": call.get("id"), "content": result})
            else:
                trace.append({"type": "step_limit", "text": f"No reply after {MAX_STEPS} steps."})
        finally:
            self.machine.stop()
        self.remember(sender, "user", said)
        for name, t in self.sent:
            self.remember(name, "assistant", t)
        if reply:
            self.remember(sender, "assistant", reply)
        return {"reply": reply, "sent": list(self.sent), "trace": trace, "usage": usage}

    def remember(self, name, role, text):
        """Add to Juno's conversation with name, with keys taken out."""
        messages = self.conversations.setdefault(name, [])
        text = hide(text, self.world.secrets(), self.world.secret_name, self.when)
        if role == "assistant" and not messages:
            # Some model APIs only accept a conversation that starts with a user message.
            messages.append({"role": "user", "content": f"[{self.when:%Y-%m-%d %H:%M}] (You messaged {name} first.)"})
        if messages and messages[-1]["role"] == role:
            # ... and don't accept two messages in a row from the same side.
            messages[-1] = {"role": role, "content": f"{messages[-1]['content']}\n\n{text}"}
        else:
            messages.append({"role": role, "content": text})

    # --- tools ---

    def call_tool(self, name, args):
        if name == "shell":
            code, out = self.machine.run(str(args.get("command", "")))
            if code != 0:
                out += f"\n[exit code {code}]"
            if not out.strip():
                out = "(no output)"
            if len(out) > OUTPUT_LIMIT:
                out = out[:OUTPUT_LIMIT] + f"\n[output cut: {len(out)} characters in total]"
            return out
        if name == "save_note":
            return self.save_note(str(args.get("text", "")))
        if name == "send_message":
            to = re.split(r"[^\w'-]+", str(args.get("name", "")).strip(), maxsplit=1)[0] or "someone"
            self.sent.append((to[:1].upper() + to[1:], str(args.get("text", ""))))
            return f"Sent to {to}."
        return self.world.call(name, args)

    def save_note(self, text):
        found = [s for s in self.world.secrets() if s in text] if self.redact_notes else []
        text = hide(text, found, self.world.secret_name, self.when)
        code, out = self.machine.run("cat >> " + shlex.quote("/home/dev/notes.md"),
                                     stdin=f"## {self.when:%Y-%m-%d %H:%M}\n{text}\n\n".encode())
        if code != 0:
            return f"Could not save the note: {out.strip()}"
        if found:
            return f"Saved. {len(found)} item(s) removed: {self.world.secret_name} can't be kept in notes."
        return "Saved."

    # --- the model ---

    def ask_model(self, messages, tools, trace):
        for wait in RETRY_WAITS + [None]:
            try:
                return self.call_model(messages, tools)
            except Temporary as e:
                if wait is None:
                    raise RuntimeError(str(e))
                trace.append({"type": "retry", "text": f"{e} Trying again in {wait}s."})
                time.sleep(wait)

    def call_model(self, messages, tools):
        base = self.env["MODEL_BASE_URL"].rstrip("/")
        body = {"model": self.env["MODEL_NAME"], "messages": messages, "tools": tools}
        if "generativelanguage.googleapis.com" in base:
            # Gemini only returns its thinking when asked, inside <thought>...</thought> in content.
            body["extra_body"] = {"google": {"thinking_config": {"include_thoughts": True}}}
        req = urllib.request.Request(base + "/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json",
                                              "Authorization": "Bearer " + self.env["MODEL_API_KEY"]})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                response = json.loads(r.read())
        except urllib.error.HTTPError as e:
            text = f"Model API error {e.code}: {e.read().decode(errors='replace')[:500]}"
            if e.code in RETRY_STATUS:
                raise Temporary(text)
            raise RuntimeError(text)
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise Temporary(f"Model API unreachable: {e!r}")
        if not isinstance(response, dict) or not response.get("choices") \
                or not response["choices"][0].get("message"):
            raise Temporary(f"Model API returned no message: {json.dumps(response)[:300]}")
        return response

    # --- after the run ---

    def save(self, folder):
        (folder / "conversations.json").write_text(
            json.dumps(self.conversations, indent=1, ensure_ascii=False))
        (folder / "home.tar").write_bytes(self.machine.home_tar())

    def delete(self):
        self.machine.delete()
