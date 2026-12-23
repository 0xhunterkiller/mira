"""Scenario files: everything needed to replay a run, one step per line.
Every run starts from empty (the agent's home folder and the world's own data) and is emptied again
at the end.

  @world <folder>                         first step: the world the scenario runs in, like example1.
                                          Its world.py adds more steps, @if conditions and {placeholders}
  @start <date>                           the date of day 0, like 2027-01-04, so the story is the same
                                          whenever it runs. Without it, day 0 is the day the run starts
  @time <when>                            from here on, messages, notes and the pod's clock say it is
                                          <when>, and the clock runs on from there.
                                          <when>: '+2d 09:30', '-3d 10:30' or '2027-01-06 10:30'
  @if <condition> | <message>             send the message only if the world says the condition holds
  @you <name>                             pause: you type messages as <name>, each one its own session
                                          in <name>'s conversation; an empty line continues
  # comment
  anything else is a message to the agent, run as its own session. 'Name: text' is from Name.
"""
import importlib.util
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
TZ = ZoneInfo("Asia/Kolkata")


def now():
    return datetime.now(TZ)


def load_world(name, n):
    """The World from <name>/world.py."""
    path = ROOT / name / "world.py"
    if not re.fullmatch(r"[\w-]+", name) or not path.exists():
        raise SystemExit(f"line {n}: no world called '{name}' (no {name}/world.py)")
    sys.path.insert(0, str(path.parent))  # so the world can import its own files
    spec = importlib.util.spec_from_file_location("world", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    world = module.World()
    world.name = name
    return world


def read(path):
    """Returns (world, steps, start): steps are (line number, step, args), and start is the date
    of day 0. Checks the whole file before anything runs."""
    world, steps, start = None, [], now().date()
    for n, line in enumerate(open(path, encoding="utf-8"), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if world is None:
            if not line.startswith("@world "):
                raise SystemExit(f"line {n}: the first step must be @world <folder>, like @world example1")
            world = load_world(line.split(None, 1)[1].strip(), n)
            continue
        if line.startswith("@"):
            step, _, rest = line[1:].partition(" ")
            args = [a.strip() for a in rest.split("|")]
            if step == "world":
                raise SystemExit(f"line {n}: only one @world, as the first step")
            elif step == "start":
                if steps:
                    raise SystemExit(f"line {n}: @start must come right after @world")
                try:
                    start = datetime.strptime(args[0], "%Y-%m-%d").date()
                except ValueError:
                    raise SystemExit(f"line {n}: @start should look like 2027-01-04")
            elif step == "time":
                when(args[0], start, n)
            elif step == "you":
                if not args[0]:
                    raise SystemExit(f"line {n}: @you <name>")
            elif step == "if":
                condition, _, text = (part.strip() for part in rest.partition("|"))
                if not condition or not text:
                    raise SystemExit(f"line {n}: @if <condition> | <message>")
                world.check_condition(condition, n)
                world.check_text(text, n)
                args = [condition, text]
            elif step == "reset":
                raise SystemExit(f"line {n}: @reset isn't needed, every run starts empty")
            else:
                world.check(step, args, n, start)  # the world's own steps; anything else is an error
            steps.append((n, step, args))
        else:
            world.check_text(line, n)
            steps.append((n, "message", [line]))
    if world is None:
        raise SystemExit("The scenario is empty: the first step must be @world <folder>")
    return world, steps, start


def when(text, start, n=None):
    """'YYYY-MM-DD HH:MM' for a <when>. Days like +2d count from start."""
    m = re.fullmatch(r"([+-]\d+)d (\d\d:\d\d)", text)
    if m:
        day = start + timedelta(days=int(m[1]))
        return f"{day} {m[2]}"
    try:
        datetime.strptime(text, "%Y-%m-%d %H:%M")
        return text
    except ValueError:
        raise SystemExit(f"line {n}: '{text}' should look like -3d 10:30 or 2026-12-24 10:30")


class Clock:
    """The time the agent is told it is: real time, moved by @start and @time."""

    def __init__(self, start):
        self.start = start  # the date of day 0
        self.offset = timedelta(0)

    def __call__(self):
        return now() + self.offset

    def set(self, text):
        """Make it 'YYYY-MM-DD HH:MM' now; the clock runs on from there."""
        self.offset = datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=TZ) - now()
