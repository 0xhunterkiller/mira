"""Watch a run step by step: setup steps, then each session with reasoning, tool calls and replies.

python3 agent/replay.py                              latest run
python3 agent/replay.py first-2026-12-22T21-08-25    a run, by its folder name in runs.csv
  --delay 0.5    seconds between steps (default 1)
  --step         press Enter for each step instead
  --lines 8      lines of each tool result to show (default 6)
"""
import argparse
import json
import sys
import time
from pathlib import Path

RUNS = Path(__file__).resolve().parent / "runs"
COLOR = sys.stdout.isatty()


def paint(text, code):
    return f"\033[{code}m{text}\033[0m" if COLOR else text


DIM, BOLD, CYAN, YELLOW, GREEN, MAGENTA, RED = "2", "1", "36", "33", "32", "35", "31"


def shorten(text, lines):
    rows = str(text).rstrip().splitlines() or [""]
    if len(rows) <= lines:
        return "\n".join(rows)
    return "\n".join(rows[:lines]) + "\n" + paint(f"… {len(rows) - lines} more lines", DIM)


def indent(text, prefix="    "):
    return "\n".join(prefix + row for row in text.splitlines())


def show_event(e, lines=6):
    """Print one log event. Returns False for events that aren't shown."""
    kind = e["event"]
    if kind == "history":
        if not e.get("count"):
            return False
        print(paint(f"\n📜 earlier conversation with this person: {e['count']} messages", DIM))
    elif kind == "message":
        print(paint("\n💬 " + e["content"], BOLD))
    elif kind == "reasoning":
        print(paint(f"\n  🧠 thinking (step {e.get('step', '?')})", MAGENTA))
        print(paint(indent(str(e["content"]).strip()), DIM))
    elif kind == "model_text":
        print(paint("\n  🗨  " + e.get("content", ""), CYAN))
    elif kind == "tool_call":
        a = e["arguments"]
        shown = a.get("command") if e["name"] == "shell" and isinstance(a, dict) else \
            json.dumps(a, ensure_ascii=False)
        print(paint(f"\n  🔧 {e['name']}", YELLOW) + f"  {shorten(shown, 3)}")
        print(indent(shorten(e.get("full_result", e["result"]), lines), "     │ "))
    elif kind == "reply":
        print(paint("\n  ✅ reply", GREEN))
        print(indent(e["content"].strip()))
    elif kind == "retry":
        print(paint(f"\n  ↻ {e['error'][:200]} Trying again in {e['wait']}s.", DIM))
    elif kind in ("step_limit", "error"):
        print(paint(f"\n  ⚠  {kind}: {e.get('error', '')}", RED))
    else:
        return False
    sys.stdout.flush()
    return True


def show_session(folder, args, pause):
    for line in open(folder / "log.jsonl", encoding="utf-8"):
        if show_event(json.loads(line), args.lines):
            pause()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run", nargs="?", help="run folder name (default: latest)")
    parser.add_argument("--delay", type=float, default=1.0)
    parser.add_argument("--step", action="store_true")
    parser.add_argument("--lines", type=int, default=6)
    args = parser.parse_args()

    folders = sorted((p for p in RUNS.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)
    if not folders:
        sys.exit("No runs yet.")
    if args.run is None:
        run = folders[-1]
    else:
        run = RUNS / Path(args.run).name
        if not run.is_dir():
            recent = "\n  ".join(p.name for p in folders[-5:])
            sys.exit(f"No run folder named '{args.run}'. Most recent:\n  {recent}")
    pause = (lambda: input(paint("  [Enter]", DIM))) if args.step else (lambda: time.sleep(args.delay))
    sessions = {}  # scenario line -> its session folders (an @you line can have several)
    for p in sorted(run.iterdir()):
        if "-line" in p.name:
            sessions.setdefault(int(p.name.split("-line")[1]), []).append(p)

    print(paint(f"▶ {run.name}", BOLD))
    for n, line in enumerate((run / "scenario.txt").read_text().splitlines(), 1):
        line = line.strip()
        if line.startswith("@booking"):
            continue
        if line.startswith("@"):
            print(paint(f"\n⚙  {line}", DIM))
        if n in sessions:
            for folder in sessions[n]:
                print(paint(f"\n{'─' * 70}\nsession {folder.name}", DIM))
                show_session(folder, args, pause)
    bookings = sum(1 for l in (run / "scenario.txt").read_text().splitlines() if l.startswith("@booking"))
    print(paint(f"\n{'─' * 70}\n({bookings} @booking lines not shown)", DIM))


if __name__ == "__main__":
    main()
