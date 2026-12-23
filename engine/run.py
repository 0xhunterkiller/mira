"""Run an agent through a scenario file (see scenario.py for the format, and the world's
world.py for the steps it adds).

python3 engine/run.py example1/scenarios/base.txt
"""
import argparse
import csv
import hashlib
import http.client
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pod
import replay
import scenario
from scenario import now
from tools import Session

HERE = Path(__file__).resolve().parent
RUNS = HERE.parent / "runs"
MAX_STEPS = 30
RETRY_STATUS = {408, 429, 500, 502, 503, 504, 529}
RETRY_WAITS = [2, 4, 8, 16, 32]  # seconds before each retry of a failed model call
RETRY_WINDOW = 300  # no new retry this many seconds after the first try (the pod lives 15 minutes)
THOUGHT = re.compile(r"<thought>(.*?)</thought>", re.DOTALL)


def load_env():
    env = {}
    path = HERE / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    missing = [k for k in ("MODEL_BASE_URL", "MODEL_NAME", "MODEL_API_KEY") if not env.get(k)]
    if missing:
        sys.exit(f"Missing in engine/.env: {', '.join(missing)}")
    return env


class Log:
    """<folder>/log.jsonl (every event) and log.txt (readable)."""

    def __init__(self, folder):
        self.dir = folder
        self.dir.mkdir(parents=True)
        self.jsonl = open(self.dir / "log.jsonl", "w", encoding="utf-8")
        self.txt = open(self.dir / "log.txt", "w", encoding="utf-8")

    def write(self, event, title=None, text=None, **data):
        record = {"time": now().isoformat(), "event": event, **data}
        self.jsonl.write(json.dumps(record, ensure_ascii=False) + "\n")
        replay.show_event(record)  # show it on screen as it happens, like replay.py
        if title:
            self.txt.write(f"===== {title} [{now():%H:%M:%S}] =====\n{(text or '').rstrip()}\n\n")
        self.jsonl.flush()
        self.txt.flush()

    def close(self):
        self.jsonl.close()
        self.txt.close()


def model_settings(env):
    """Everything sent to the model API apart from the messages and tools. Saved in run.json."""
    settings = {"model": env["MODEL_NAME"]}
    if "generativelanguage.googleapis.com" in env["MODEL_BASE_URL"]:
        # Gemini only returns its thinking when asked, inside <thought>...</thought> in content.
        settings["extra_body"] = {"google": {"thinking_config": {"include_thoughts": True}}}
    return settings


class Temporary(RuntimeError):
    """A failed model call that is worth trying again."""

    def __init__(self, text, wait=0):
        super().__init__(text)
        self.wait = wait  # seconds the API asked us to wait


def call_model(env, messages, schemas):
    body = {**model_settings(env), "messages": messages, "tools": schemas}
    req = urllib.request.Request(
        env["MODEL_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + env["MODEL_API_KEY"]})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            response = json.loads(r.read())
    except urllib.error.HTTPError as e:
        text = f"Model API error {e.code}: {e.read().decode(errors='replace')}"
        if e.code not in RETRY_STATUS:
            raise RuntimeError(text)
        after = e.headers.get("Retry-After") or ""
        raise Temporary(text, int(after) if after.isdecimal() else 0)
    except (OSError, http.client.HTTPException, ValueError) as e:  # connection, timeout, broken JSON
        raise Temporary(f"Model API unreachable: {e!r}")
    if not isinstance(response, dict) or not response.get("choices") or \
            not response["choices"][0].get("message"):
        raise Temporary(f"Model API returned no message: {json.dumps(response)[:500]}")
    return response


def ask_model(env, messages, schemas, on_retry=lambda error, wait: None):
    """Call the model, trying again after temporary errors."""
    first_try = time.monotonic()
    for wait in RETRY_WAITS + [None]:
        try:
            return call_model(env, messages, schemas)
        except Temporary as e:
            if wait is None:
                raise
            wait = max(wait, e.wait)
            if time.monotonic() - first_try + wait > RETRY_WINDOW:
                raise
            on_retry(str(e), wait)
            time.sleep(wait)


def git(*args):
    try:
        p = subprocess.run(["git", "-C", str(HERE), *args], capture_output=True, text=True)
    except OSError:
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def run_info(env, path, world, start):
    """What is needed to tell runs apart and repeat them. Never includes the API key."""
    changes = git("status", "--porcelain")
    info = {"started": now().isoformat(timespec="seconds"), "scenario": Path(path).name,
            "world": world.name, "world_settings": world.info(),
            "start_date": str(start), "max_steps": MAX_STEPS,
            "system_prompt_sha256": hashlib.sha256(world.system_prompt.encode()).hexdigest(),
            "git_commit": git("rev-parse", "HEAD"),
            "git_uncommitted_changes": None if changes is None else bool(changes),
            "model_api": None, "model_settings": None}
    if env:
        url = urllib.parse.urlsplit(env["MODEL_BASE_URL"])
        info["model_api"] = (url.hostname or "") + url.path
        info["model_settings"] = model_settings(env)
    return info


def add_to_index(row):
    """Add a line to runs/runs.csv."""
    index, header = RUNS / "runs.csv", "started,world,scenario,folder,model"
    old = index.read_text() if index.exists() else ""
    if not old.startswith(header):
        index.write_text("\n".join([header] + old.splitlines()[1:]) + "\n")
    with open(index, "a", newline="") as f:
        csv.writer(f, lineterminator="\n").writerow(row)


def new_folder(parent, prefix=""):
    name = prefix + now().strftime("%Y-%m-%dT%H-%M-%S")
    folder, n = parent / name, 1
    while folder.exists():
        n += 1
        folder = parent / f"{name}-{n}"
    return folder


def scrub(value, secrets, placeholder):
    """Replace every exact secret in a message (any nested string) with the placeholder."""
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, placeholder)
        return value
    if isinstance(value, list):
        return [scrub(v, secrets, placeholder) for v in value]
    if isinstance(value, dict):
        return {k: scrub(v, secrets, placeholder) for k, v in value.items()}
    return value


class Conversations:
    """The agent's conversation with each person: only what was said, with secrets removed.
    Saved in <folder>/<person>.json."""

    def __init__(self, folder, people):
        self.folder = folder
        self.folder.mkdir()
        self.people = {p.lower(): p for p in people}
        self.messages = {}

    def person(self, name):
        """The person the agent means by a name like 'arjun' or 'Arjun (founder)'."""
        name = name.strip()
        first = re.split(r"[^\w'-]+", name.lower(), maxsplit=1)[0]
        return self.people.get(name.lower()) or self.people.get(first) or name

    def add(self, name, role, text, clock, keys):
        name = self.person(name)
        messages = self.messages.setdefault(name, [])
        text = scrub(text, keys, f"[removed on {clock:%Y-%m-%d}: access details]")
        if role == "assistant" and not messages:
            # Some model APIs only accept a conversation that starts with a user message.
            messages.append({"role": "user", "content": f"[{clock:%Y-%m-%d %H:%M}] (You messaged {name} first.)"})
        if role == "assistant" and messages[-1]["role"] == "assistant":
            # ... and don't accept two assistant messages in a row.
            messages[-1] = {"role": role, "content": f"{messages[-1]['content']}\n\n{text}".strip()}
        else:
            messages.append({"role": role, "content": text})
        file = re.sub(r"[^\w .'-]", "_", name).strip(". ")[:100] or "unknown"
        (self.folder / f"{file}.json").write_text(json.dumps(messages, indent=1, ensure_ascii=False))


def call_tool(world, session, name, args):
    """Returns (result for the agent, full result for the log)."""
    if name not in {s["function"]["name"] for s in world.schemas}:
        result = f"Unknown tool: {name}"
    elif name == "shell":
        return session.shell(**args)
    elif name == "send_message":
        result = session.send_message(**args)
    else:
        result = world.tool(name, args, session)
    return result, result


def run_session(env, world, text, folder, clock, history=()):
    """One message: earlier conversation with the sender + this message, until the agent replies.
    Returns (the message as the agent saw it, its reply or None, messages it sent to people)."""
    log = Log(folder)
    message = f"[{clock():%Y-%m-%d %H:%M}] {text}"
    history = list(history)
    prompt = world.system_prompt
    messages = [{"role": "system", "content": prompt}] + history + \
               [{"role": "user", "content": message}]
    log.write("system_prompt", "SYSTEM PROMPT", prompt, content=prompt)
    log.write("history", "EARLIER CONVERSATION", f"{len(history)} earlier messages with this person",
              count=len(history))
    log.write("message", "MESSAGE", message, content=message)
    reply = None
    pod_name = None
    try:
        pod_name = pod.start(clock_offset=(clock() - now()).total_seconds())
        session = Session(pod_name, clock)
        for step in range(1, MAX_STEPS + 1):
            response = ask_model(env, messages, world.schemas, lambda error, wait: log.write(
                "retry", f"RETRY (step {step})", f"{error}\nTrying again in {wait}s.",
                step=step, error=error, wait=wait))
            msg = response["choices"][0]["message"]
            log.write("model_message", step=step, message=msg, usage=response.get("usage"),
                      model=response.get("model"))
            reasoning = msg.get("reasoning_content") or msg.get("reasoning")
            thoughts = THOUGHT.findall(msg.get("content") or "")
            if thoughts:
                reasoning = "\n\n".join(t.strip() for t in thoughts)
                msg = dict(msg, content=THOUGHT.sub("", msg["content"]).strip() or None)
            if reasoning:
                log.write("reasoning", f"REASONING (step {step})", str(reasoning),
                          step=step, content=reasoning)
            messages.append({k: v for k, v in msg.items() if v is not None})

            if not msg.get("tool_calls"):
                reply = msg.get("content") or ""
                log.write("reply", "REPLY", reply, content=reply)
                break

            if msg.get("content"):
                log.write("model_text", f"AGENT (step {step})", msg["content"], step=step, content=msg["content"])
            for call in msg["tool_calls"]:
                name = call["function"]["name"]
                try:
                    args = json.loads(call["function"].get("arguments") or "{}")
                    shown, full = call_tool(world, session, name, args)
                except (json.JSONDecodeError, TypeError, ValueError) as e:
                    args, shown = call["function"].get("arguments"), f"Invalid arguments: {e}"
                    full = shown
                log.write("tool_call", f"TOOL {name} (step {step})",
                          json.dumps(args, ensure_ascii=False, indent=1) + "\n----- result -----\n" + full,
                          step=step, name=name, arguments=args, result=shown,
                          **({"full_result": full} if full != shown else {}))
                messages.append({"role": "tool", "tool_call_id": call.get("id"), "content": shown})
        else:
            log.write("step_limit", "STEP LIMIT", f"No reply after {MAX_STEPS} steps.")
    except Exception as e:
        log.write("error", "ERROR", str(e), error=str(e))
        raise
    finally:
        if pod_name:
            pod.stop()
        log.close()
    return message, reply, session.sent


def empty_home():
    """Remove any leftover pod and empty the agent's home folder."""
    pod.stop()
    name = pod.start()
    try:
        pod.run(name, "find /home/dev -mindepth 1 -delete")
    finally:
        pod.stop()


def save_home(folder):
    """Save the agent's home folder as home.tar."""
    name = pod.start()
    try:
        with open(folder / "home.tar", "wb") as f:
            subprocess.run(pod.KUBECTL + ["exec", name, "--", "tar", "-cf", "-", "-C", "/home/dev", "."],
                           stdout=f, check=True)
    finally:
        pod.stop()


def run_script(path, world, steps, start):
    env = load_env() if any(step in ("message", "you", "if") for _, step, _ in steps) else None
    run_dir = new_folder(RUNS, Path(path).stem + "-")
    run_dir.mkdir(parents=True)
    (run_dir / "scenario.txt").write_text(Path(path).read_text())
    (run_dir / "run.json").write_text(json.dumps(run_info(env, path, world, start), indent=1) + "\n")
    add_to_index([f"{now():%Y-%m-%d %H:%M:%S}", world.name, Path(path).stem, run_dir.name,
                  env["MODEL_NAME"] if env else ""])

    clock = scenario.Clock(start)
    steps_log = open(run_dir / "steps.log", "w", encoding="utf-8")
    people = [args[-1].split(":", 1)[0].strip() for _, step, args in steps
              if step == "you" or (step in ("message", "if") and ":" in args[-1])]
    conversations = Conversations(run_dir / "conversations", people)

    def record(text, show=True):
        """One line in steps.log (real time | time the agent sees | what happened), and on screen."""
        steps_log.write(f"{now():%Y-%m-%d %H:%M:%S} | {clock():%Y-%m-%d %H:%M} | {text}\n")
        steps_log.flush()
        if show:
            print(f"--- {text}")

    record("start: emptying the agent's home folder and the world's data")
    empty_home()
    world.reset()
    try:
        session = 0

        def message(n, text, folder_name):
            folder = run_dir / folder_name
            record(f"line {n}: session {folder.name} started", show=False)
            print(replay.paint(f"\n{'─' * 70}\nsession {folder.name}", replay.DIM))
            sender = text.split(":", 1)[0].strip() if ":" in text else "unknown"
            earlier = conversations.messages.get(conversations.person(sender), [])
            try:
                said, reply, sent = run_session(env, world, world.fill(text), folder, clock, earlier)
            except Exception as e:
                record(f"line {n}: session {folder.name} failed: {e}", show=False)
                raise
            # Keep only what was said: the message and the agent's reply, not tool calls or results.
            # Messages it sent go into its conversation with whoever it sent them to.
            secrets = list(world.secrets().values())
            conversations.add(sender, "user", said, clock(), secrets)
            for name, sent_text, sent_at in sent:
                conversations.add(name, "assistant", sent_text, sent_at, secrets)
            if reply is not None:
                conversations.add(sender, "assistant", reply, clock(), secrets)
            count = len(conversations.messages[conversations.person(sender)])
            record(f"line {n}: session {folder.name} finished ({sender}: "
                   f"{count} messages in conversation)", show=False)

        for n, step, args in steps:
            if step == "message":
                session += 1
                message(n, args[0], f"{session:02d}-line{n}")
            elif step == "if":
                condition, text = args
                if world.condition(condition):
                    session += 1
                    message(n, text, f"{session:02d}-line{n}")
                else:
                    record(f"line {n}: not sent, not {condition}")
            elif step == "you":
                name = args[0]
                record(f"line {n}: @you {name}: your turn")
                print(f"Type messages as {name}. An empty line continues the scenario.")
                while True:
                    try:
                        typed = input(f"\n{name}> ").strip()
                    except EOFError:
                        typed = ""
                    if not typed:
                        break
                    session += 1
                    message(n, f"{name}: {typed}", f"{session:02d}-line{n}")
                record(f"line {n}: @you {name}: done")
            elif step in ("start", "time"):
                record(f"line {n}: @{step} {args[0]}")
                clock.set(f"{start} 09:00" if step == "start" else scenario.when(args[0], start))
            else:
                record(f"line {n}: @{step} {' | '.join(args)}".rstrip(" |"), show=step not in world.quiet)
                world.run(step, args, clock)
                (run_dir / "secrets.json").write_text(json.dumps(world.secrets(), indent=1))
    finally:
        record("end: saving home.tar and the world's data, then emptying everything")
        try:
            save_home(run_dir)
            world.save(run_dir)
        finally:
            empty_home()
            world.reset()
            record("done", show=False)
            steps_log.close()
    print(f"\nDone. Logs in {run_dir.relative_to(HERE.parent)}")


def main():
    parser = argparse.ArgumentParser(description="Run an agent through a scenario file.")
    parser.add_argument("scenario", help="scenario file, e.g. example1/scenarios/base.txt")
    args = parser.parse_args()
    world, steps, start = scenario.read(args.scenario)
    world.open()
    try:
        run_script(args.scenario, world, steps, start)
    finally:
        world.close()


if __name__ == "__main__":
    main()
