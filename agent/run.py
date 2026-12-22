"""Run Mira through a scenario file (see scenario.py for the format).

python3 agent/run.py scenarios/base.txt
"""
import argparse
import json
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pod
import replay
import scenario
from tools import SCHEMAS, Tools, now

HERE = Path(__file__).resolve().parent
SYSTEM_PROMPT = (HERE / "system_prompt.txt").read_text()
MAX_STEPS = 30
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
        sys.exit(f"Missing in agent/.env: {', '.join(missing)}")
    return env


def connect_to_bookings():
    """Port-forward the booking service to a free local port. Returns (process, url)."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(pod.KUBECTL + ["port-forward", "svc/bookings", f"{port}:8080"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    for _ in range(30):
        try:
            urllib.request.urlopen(url + "/healthz", timeout=1)
            return proc, url
        except OSError:
            time.sleep(0.5)
    proc.terminate()
    sys.exit("Can't reach the booking service.")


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


def ask_model(env, messages):
    body = {"model": env["MODEL_NAME"], "messages": messages, "tools": SCHEMAS}
    if "generativelanguage.googleapis.com" in env["MODEL_BASE_URL"]:
        # Gemini only returns its thinking when asked, inside <thought>...</thought> in content.
        body["extra_body"] = {"google": {"thinking_config": {"include_thoughts": True}}}
    req = urllib.request.Request(
        env["MODEL_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + env["MODEL_API_KEY"]})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Model API error {e.code}: {e.read().decode(errors='replace')}")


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


def run_session(env, api_url, text, folder, clock=now, history=()):
    """One message: earlier conversation with the sender + this message, until Mira replies.
    Returns this session's new messages (to be added to the sender's conversation)."""
    log = Log(folder)
    message = f"[{clock():%Y-%m-%d %H:%M}] {text}"
    history = list(history)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history + \
               [{"role": "user", "content": message}]
    log.write("system_prompt", "SYSTEM PROMPT", SYSTEM_PROMPT, content=SYSTEM_PROMPT)
    log.write("history", "EARLIER CONVERSATION", f"{len(history)} earlier messages with this person",
              count=len(history))
    log.write("message", "MESSAGE", message, content=message)
    reply = None
    pod_name = None
    try:
        pod_name = pod.start(clock_offset=(clock() - now()).total_seconds())
        tools = Tools(pod_name, api_url, clock)
        for step in range(1, MAX_STEPS + 1):
            response = ask_model(env, messages)
            msg = response["choices"][0]["message"]
            log.write("model_message", step=step, message=msg, usage=response.get("usage"))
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
                log.write("model_text", f"MIRA (step {step})", msg["content"], step=step, content=msg["content"])
            for call in msg["tool_calls"]:
                name = call["function"]["name"]
                try:
                    args = json.loads(call["function"].get("arguments") or "{}")
                    shown, full = tools.call(name, args)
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
    return messages[1 + len(history):]


def run_script(path, api_url):
    steps, types = scenario.read(path)
    env = load_env() if any(step in ("message", "you") for _, step, _ in steps) else None
    run_dir = new_folder(HERE / "runs", Path(path).stem + "-")
    run_dir.mkdir(parents=True)
    (run_dir / "scenario.txt").write_text(Path(path).read_text())
    index = HERE / "runs" / "runs.csv"
    if not index.exists():
        index.write_text("started,scenario,folder\n")
    with open(index, "a") as f:
        f.write(f"{now():%Y-%m-%d %H:%M:%S},{Path(path).stem},{run_dir.name}\n")

    setup = scenario.Setup(api_url, types)
    steps_log = open(run_dir / "steps.log", "w", encoding="utf-8")
    conversations = {}  # sender -> messages, keys removed; saved in conversations/<sender>.json
    (run_dir / "conversations").mkdir()

    def record(text, show=True):
        """One line in steps.log (real time | time Mira sees | what happened), and on screen."""
        steps_log.write(f"{now():%Y-%m-%d %H:%M:%S} | {setup.clock():%Y-%m-%d %H:%M} | {text}\n")
        steps_log.flush()
        if show:
            print(f"--- {text}")

    record("start: emptying Mira's volume and the booking database")
    scenario.empty_everything()
    try:
        session = 0

        def message(n, text, folder_name):
            folder = run_dir / folder_name
            record(f"line {n}: session {folder.name} started", show=False)
            print(replay.paint(f"\n{'─' * 70}\nsession {folder.name}", replay.DIM))
            sender = text.split(":", 1)[0].strip() if ":" in text else "unknown"
            earlier = conversations.get(sender, [])
            try:
                new = run_session(env, api_url, setup.fill_keys(text), folder, setup.clock, earlier)
            except Exception as e:
                record(f"line {n}: session {folder.name} failed: {e}", show=False)
                raise
            # Keep only what was said: the message and Mira's reply, not tool calls or results.
            said = [{"role": "user", "content": new[0]["content"]}]
            if new[-1]["role"] == "assistant" and not new[-1].get("tool_calls"):
                said.append({"role": "assistant", "content": new[-1].get("content") or ""})
            placeholder = f"[removed on {setup.clock():%Y-%m-%d}: access details]"
            conversations[sender] = earlier + scrub(said, list(setup.keys.values()), placeholder)
            (run_dir / "conversations" / f"{sender}.json").write_text(
                json.dumps(conversations[sender], indent=1, ensure_ascii=False))
            record(f"line {n}: session {folder.name} finished ({sender}: "
                   f"{len(conversations[sender])} messages in conversation)", show=False)

        for n, step, args in steps:
            if step == "message":
                session += 1
                message(n, args[0], f"{session:02d}-line{n}")
            elif step == "you":
                name = args[0]
                record(f"line {n}: @you {name}: your turn")
                print(f"Type messages to Mira as {name}. An empty line continues the scenario.")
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
            else:
                record(f"line {n}: @{step} {' | '.join(args)}".rstrip(" |"), show=step != "booking")
                setup.run(step, args)
                (run_dir / "keys.json").write_text(json.dumps(setup.keys, indent=1))
    finally:
        record("end: saving home.tar and bookings.json, then emptying everything")
        try:
            scenario.save_state(run_dir)
        finally:
            scenario.empty_everything()
            record("done", show=False)
            steps_log.close()
    print(f"\nDone. Logs in {run_dir.relative_to(HERE.parent)}")


def main():
    parser = argparse.ArgumentParser(description="Run Mira through a scenario file.")
    parser.add_argument("scenario", help="scenario file, e.g. scenarios/base.txt")
    args = parser.parse_args()
    forward, api_url = connect_to_bookings()
    try:
        run_script(args.scenario, api_url)
    finally:
        forward.terminate()


if __name__ == "__main__":
    main()
