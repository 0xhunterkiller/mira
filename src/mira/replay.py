# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""Play back a run from its chat.jsonl: messages, replies, actions, time jumps, !if and !expect results.

python -m mira.replay                    the latest run in ./runs
python -m mira.replay dog-river          a run by name (in ./runs), or a path to its folder
  --runs DIR     where to look for runs by name (default ./runs)
  --delay 0.5    seconds between lines (default 0: all at once)
  --step         press Enter for each line
"""
import argparse
import json
import sys
import time
from pathlib import Path

from .engine import expects_table

COLOR = sys.stdout.isatty()
DIM, BOLD, CYAN, YELLOW, GREEN, RED, MAGENTA = "2", "1", "36", "33", "32", "31", "35"


def paint(text, code):
    return f"\033[{code}m{text}\033[0m" if COLOR else text


def find_run(name, runs):
    if name:
        path = Path(name)
        if (path / "chat.jsonl").exists():
            return path
        if (runs / name / "chat.jsonl").exists():
            return runs / name
        sys.exit(f"No run called '{name}' in {runs}")
    found = sorted((p for p in runs.glob("*/chat.jsonl")), key=lambda p: p.stat().st_mtime)
    if not found:
        sys.exit(f"No runs in {runs}")
    return found[-1].parent


def shorten(text, lines=4):
    rows = str(text).rstrip().splitlines() or [""]
    more = f"\n{paint(f'… {len(rows) - lines} more lines', DIM)}" if len(rows) > lines else ""
    return "\n".join(rows[:lines]) + more


def indent(text, prefix="          "):
    return "\n".join(prefix + row for row in str(text).splitlines())


def as_text(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def show_thinking(thought):
    return [paint("        🧠 thinking", MAGENTA), paint(indent(as_text(thought)), DIM)]


def show_tool_call(name, args, result):
    return [paint(f"        🔧 {name}", CYAN) + f" {shorten(as_text(args), 2)}",
            indent(shorten(as_text(result)), "          │ ")]


def show_extra(event):
    """What a reply's extras show: extras["trace"] in order before the reply, the rest after it.
    Runs saved before extras had thinking, tool_calls and meta on the reply; those show the same way."""
    before = []
    extras = dict(event.get("extras") or {})
    trace = extras.pop("trace", None)
    if isinstance(trace, list):
        for item in trace:
            if isinstance(item, dict) and "thinking" in item and "tool_call" not in item:
                before += show_thinking(item["thinking"])
            elif isinstance(item, dict) and "tool_call" in item:
                before += show_tool_call(item["tool_call"], item.get("args"), item.get("result"))
            else:
                before.append(paint(indent(shorten(as_text(item), 2)), DIM))
    elif trace is not None:
        extras["trace"] = trace  # not a list: shown as it is, with the rest
    for thought in event.get("thinking", []):  # older runs
        before += show_thinking(thought)
    for call in event.get("tool_calls", []):
        before += show_tool_call(call.get("name"), call.get("args"), call.get("result"))
    rest = {**(event.get("meta") or {}), **extras}
    after = paint("        " + "  ".join(f"{k}={as_text(v)}" for k, v in rest.items()), DIM) if rest else None
    return before, after


def line(event):
    """How one chat.jsonl event is shown, or None to skip it."""
    t = event.get("time", "")[:16].replace("T", " ")
    stamp = paint(f"[{t}]", DIM)
    if "error" in event:
        return f"{stamp} {paint('✗ ' + event['error'], RED)}"
    if isinstance(event.get("agent"), dict):
        about = "  ".join(f"{k}={v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}"
                          for k, v in event["agent"].items())
        return paint(f"agent: {about}", DIM)
    if "warning" in event:
        return f"{stamp} {paint('⚠ ' + event['warning'], YELLOW)}"
    if "step" in event:
        step = event["step"]
        if step in ("start", "end"):
            return paint(f"── {step} ──", DIM)
        if step.startswith("@"):
            return f"{stamp} {paint('⚙ ' + step, YELLOW)}"
        if step.startswith("!if"):
            taken = event.get("result")
            return f"{stamp} {paint(step + (' → yes' if taken else ' → no'), MAGENTA)}"
        if step.startswith("!expect"):
            if event.get("label"):
                step = step.replace("!expect", f'!expect "{event["label"]}"', 1)
            if event.get("expect"):
                return f"{stamp} {paint(step + ' → ✓', MAGENTA)}"
            failed = f"{step} → ✗ (line {event.get('line')})"
            return f"{stamp} {paint(failed, RED)}"
        if step.startswith(("!time", "!later")):
            return f"{stamp} {paint('⏱ ' + step, DIM)}"
        return f"{stamp} {paint(step, DIM)}"
    if "from" in event:
        who, to, text = event["from"], event["to"], event.get("text")
        if who == "agent":
            if text is None:
                shown = f"        {paint(f'(no reply to {to})', DIM)}"
            else:
                shown = "        " + paint(f"agent → {to}:", GREEN) + " " + text.replace("\n", "\n        ")
            before, after = show_extra(event)
            return "\n".join(before + [shown] + ([after] if after else []))
        return f"{stamp} {paint(who + ':', BOLD)} {text}"
    return None


def main():
    parser = argparse.ArgumentParser(description="Play back a mira run.")
    parser.add_argument("run", nargs="?", help="run name or folder (default: the latest)")
    parser.add_argument("--runs", default="runs", help="where runs are (default: ./runs)")
    parser.add_argument("--delay", type=float, default=0)
    parser.add_argument("--step", action="store_true")
    args = parser.parse_args()

    folder = find_run(args.run, Path(args.runs))
    print(paint(f"▶ {folder.name}", BOLD))
    expects = []
    for raw in (folder / "chat.jsonl").read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:  # a line still being written, if the run isn't over
            continue
        if "expect" in event:
            expects.append((event.get("line"), event.get("label") or event["step"].removeprefix("!expect "),
                            event["expect"]))
        text = line(event)
        if text is None:
            continue
        print(text, flush=True)
        if args.step:
            input(paint("  [Enter]", DIM))
        elif args.delay:
            time.sleep(args.delay)
    if expects:
        print("\n" + expects_table(expects))
    print(paint(f"\nThe interface's log: {folder / 'interface.log'}", DIM))


if __name__ == "__main__":
    import signal
    if hasattr(signal, "SIGPIPE"):  # not on Windows
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # quit quietly when less or head stops reading
    main()
