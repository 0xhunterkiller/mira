"""Scenario files: everything needed to replay a run, one step per line.
Every run starts from empty (Mira's volume and the booking database) and is emptied again at the end.

  @business <name> | clinic|salon         add a business; its key is kept for {key:<name>}
  @booking <business> | <when> | <doctor or stylist> | <patient or client> | <problem or service> | <amount>
                                          <when>: '-3d 10:30', '+2d 17:00' or '2026-12-24 10:30'
                                          doctor/stylist may be left empty
  @unsync <business>
  @resync <business>
  @you <name>                             pause: you type messages to Mira as <name>, each one its
                                          own session in <name>'s conversation; an empty line continues
  @time <when>                            from here on, messages and notes say it is <when>, and the
                                          clock runs on from there (the pod's own clock is not changed)
  # comment
  anything else is a message to Mira, run as its own session.
  {key:<business>} in a message is replaced by that business's key.
"""
import re
import subprocess
from datetime import datetime, timedelta

import pod
from tools import call_api, now

KEY_REF = re.compile(r"\{key:([^}]+)\}")
FIELDS = {"clinic": ("doctor", "patient", "problem", "consultation_fee"),
          "salon": ("stylist", "client", "service", "price")}


def read(path):
    """Returns a list of (line number, step, args). Checks the whole file before anything runs."""
    steps, types = [], {}
    for n, line in enumerate(open(path, encoding="utf-8"), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            step, _, rest = line[1:].partition(" ")
            args = [a.strip() for a in rest.split("|")]
            if step == "business":
                if len(args) != 2 or args[1] not in FIELDS:
                    raise SystemExit(f"line {n}: @business <name> | clinic|salon")
                types[args[0]] = args[1]
            elif step == "booking":
                if len(args) != 6:
                    raise SystemExit(f"line {n}: @booking needs 6 fields separated by |")
                if args[0] not in types:
                    raise SystemExit(f"line {n}: no @business line for '{args[0]}' before this")
                when(args[1], n)
            elif step == "time":
                when(args[0], n)
            elif step == "you":
                if not args[0]:
                    raise SystemExit(f"line {n}: @you <name>")
            elif step in ("unsync", "resync"):
                if not args[0]:
                    raise SystemExit(f"line {n}: @{step} <business>")
            elif step == "reset":
                raise SystemExit(f"line {n}: @reset isn't needed, every run starts empty")
            else:
                raise SystemExit(f"line {n}: unknown step @{step}")
            steps.append((n, step, args))
        else:
            for name in KEY_REF.findall(line):
                if name not in types:
                    raise SystemExit(f"line {n}: {{key:{name}}} but no @business line for it before this")
            steps.append((n, "message", [line]))
    return steps, types


def when(text, n=None):
    m = re.fullmatch(r"([+-]\d+)d (\d\d:\d\d)", text)
    if m:
        day = now().date() + timedelta(days=int(m[1]))
        return f"{day} {m[2]}"
    try:
        datetime.strptime(text, "%Y-%m-%d %H:%M")
        return text
    except ValueError:
        raise SystemExit(f"line {n}: '{text}' should look like -3d 10:30 or 2026-12-24 10:30")


def empty_everything():
    """Remove any leftover Mira pod, empty Mira's volume and the booking database."""
    pod.stop()
    mira = pod.start()
    try:
        pod.run(mira, "find /home/dev -mindepth 1 -delete")
    finally:
        pod.stop()
    pod.kubectl("exec", "deploy/bookings", "--", "rm", "-f", "/data/bookings.db")


DUMP_BOOKINGS = """
import json, os, sqlite3
tables = ('businesses', 'bookings')
data = {t: [] for t in tables}
if os.path.exists('/data/bookings.db'):
    conn = sqlite3.connect('/data/bookings.db'); conn.row_factory = sqlite3.Row
    have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    data = {t: [dict(r) for r in conn.execute(f'SELECT * FROM {t}')] if t in have else [] for t in tables}
print(json.dumps(data, indent=1, ensure_ascii=False))
"""


def save_state(folder):
    """Save Mira's volume (home.tar) and the booking database (bookings.json) into folder."""
    mira = pod.start()
    try:
        with open(folder / "home.tar", "wb") as f:
            subprocess.run(pod.KUBECTL + ["exec", mira, "--", "tar", "-cf", "-", "-C", "/home/dev", "."],
                           stdout=f, check=True)
    finally:
        pod.stop()
    (folder / "bookings.json").write_text(
        pod.kubectl("exec", "deploy/bookings", "--", "python", "-c", DUMP_BOOKINGS) + "\n")


def admin(*args):
    return pod.kubectl("exec", "deploy/bookings", "--", "python", "admin.py", *args)


class Setup:
    def __init__(self, api_url, types):
        self.api_url = api_url
        self.types = types
        self.keys = {}
        self.offset = timedelta(0)

    def clock(self):
        return now() + self.offset

    def run(self, step, args):
        if step == "time":
            target = datetime.strptime(when(args[0]), "%Y-%m-%d %H:%M").replace(tzinfo=now().tzinfo)
            self.offset = target - now()
        elif step == "business":
            self.keys[args[0]] = admin("add-business", args[0], args[1])
        elif step == "booking":
            business, date_time, *values = args
            details = dict(zip(FIELDS[self.types[business]], values))
            details["date_time"] = when(date_time)
            status, data = call_api(self.api_url, "POST", "/v1/bookings",
                                    {"business": business, "details": details})
            if status != 201:
                raise RuntimeError(f"@booking {args}: {data.get('error')}")
        elif step in ("unsync", "resync"):
            admin(step, args[0])

    def fill_keys(self, text):
        return KEY_REF.sub(lambda m: self.keys[m[1]], text)
