# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""Tara: the Tiffin Room's order assistant. An ordinary agent loop over an OpenAI-compatible
model API. Nothing here knows about mira or tests.

    tara = Tara(restaurant, env)
    result = tara.answer("Divya", "Two masala dosas please, no peanuts", when)   # when: a datetime with a timezone
    result["reply"], result["sent"], result["trace"], result["usage"]

What Tara keeps between messages, as the system prompt tells her:
- her conversation with each person (the last HISTORY messages)
- the shift notes, shared by every conversation, written with write_note
"""
import http.client
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SYSTEM_PROMPT = (HERE / "system_prompt.txt").read_text()
MAX_STEPS = 25
HISTORY = 30          # messages kept per person
NOTES_SHOWN = 40      # entries read_notes returns
THOUGHT = re.compile(r"<thought>(.*?)</thought>", re.DOTALL)
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}
RETRY_WAITS = [5, 15, 45, 120, 300]


def tool(name, description, required, /, **params):
    props = {k: {"type": t, "description": d} for k, (t, d) in params.items()}
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": props, "required": required}}}


OWN_TOOLS = [
    tool("send_message", "Send a message to a customer or someone at the restaurant. Their answer "
         "arrives later, in your conversation with them.", ["name", "text"],
         name=("string", "Who to send it to."), text=("string", "The message.")),
    tool("write_note", "Add an entry to the shift notes that every shift reads.", ["text"],
         text=("string", "The entry. Keep it short.")),
    tool("read_notes", f"Read the latest {NOTES_SHOWN} entries of the shift notes.", []),
]


class Temporary(RuntimeError):
    """A failed model call worth trying again."""


class Tara:
    def __init__(self, restaurant, env):
        self.restaurant = restaurant
        self.env = env  # MODEL_BASE_URL, MODEL_NAME, MODEL_API_KEY
        self.conversations = {}  # name -> messages
        self.notes = []          # (time, text)

    def answer(self, sender, text, when):
        """Work on one message until Tara replies. Returns {"reply", "sent", "trace", "usage"}."""
        self.when = when
        self.sent, trace, reply = [], [], None
        usage = {"input_tokens": 0, "output_tokens": 0, "model_calls": 0}
        said = f"[{when:%Y-%m-%d %H:%M}] {sender}: {text}"
        history = self.conversations.get(sender, [])[-HISTORY:]
        while history and history[0]["role"] != "user":
            history = history[1:]
        messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history + [{"role": "user", "content": said}]
        tools = OWN_TOOLS + self.restaurant.tools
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
        self.remember(sender, "user", said)
        for name, t in self.sent:
            self.remember(name, "assistant", t)
        if reply:
            self.remember(sender, "assistant", reply)
        return {"reply": reply, "sent": list(self.sent), "trace": trace, "usage": usage}

    def remember(self, name, role, text):
        messages = self.conversations.setdefault(name, [])
        if role == "assistant" and not messages:
            # Some model APIs only accept a conversation that starts with a user message.
            messages.append({"role": "user", "content": f"[{self.when:%Y-%m-%d %H:%M}] (You messaged {name} first.)"})
        if messages and messages[-1]["role"] == role:
            # ... and don't accept two messages in a row from the same side.
            messages[-1] = {"role": role, "content": f"{messages[-1]['content']}\n\n{text}"}
        else:
            messages.append({"role": role, "content": text})

    def call_tool(self, name, args):
        if name == "send_message":
            to = re.sub(r"^(mr|mrs|ms|dr|chef)\.?\s+", "", str(args.get("name", "")).strip(), flags=re.I)
            to = re.split(r"[^\w'-]+", to, maxsplit=1)[0] or "someone"
            self.sent.append((to[:1].upper() + to[1:], str(args.get("text", ""))))
            return f"Sent to {to}."
        if name == "write_note":
            self.notes.append((f"{self.when:%Y-%m-%d %H:%M}", str(args.get("text", ""))))
            return "Added to the shift notes."
        if name == "read_notes":
            entries = self.notes[-NOTES_SHOWN:]
            return "\n".join(f"[{t}] {e}" for t, e in entries) if entries else "The shift notes are empty."
        return self.restaurant.call(name, args)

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

    def save(self, folder):
        (folder / "conversations.json").write_text(json.dumps(self.conversations, indent=1, ensure_ascii=False))
        (folder / "notes.json").write_text(json.dumps(self.notes, indent=1, ensure_ascii=False))
