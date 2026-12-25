# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""The order of a jump: on_time first, then mira's clock. Time the world spends getting there
counts toward the jump instead of being added after it, and the clock never goes back."""
import json
import subprocess
import sys

# A world that takes a while to get to each new time, like one that really waits. Instead of
# sleeping for minutes, it moves mira's running clock on by that much, as if the time had passed.
INTERFACE = """
from datetime import timedelta
import mira
import mira.engine

TAKES = [3, 5, 0]  # minutes the world takes, for each jump in turn

@mira.call_agent
def talk(user, text, now): return "ok"

@mira.on_time
def tick(now):
    mira.log(f"on_time {now:%H:%M} mira.now {mira.now():%H:%M}")
    if now > mira.now() + timedelta(seconds=1):  # a jump, not the call at the start
        mira.engine.CURRENT.clock.offset += timedelta(minutes=TAKES.pop(0))

mira.run()
"""

SCENARIO = """!mira 1.0
!start_time 2027-01-04 09:00 UTC
!user P
!later 3m
P: one
!later 2m
P: two
!time +0d 10:00
P: three
"""


def test_world_gets_there_first(tmp_path):
    (tmp_path / "iface.py").write_text(INTERFACE)
    (tmp_path / "s.txt").write_text(SCENARIO)
    p = subprocess.run([sys.executable, str(tmp_path / "iface.py"), str(tmp_path / "s.txt"),
                        "--runs", str(tmp_path / "runs")], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
    run = next(f for f in (tmp_path / "runs").iterdir() if f.is_dir())
    chat = [json.loads(l) for l in (run / "chat.jsonl").read_text().splitlines()]
    sent = {e["text"]: e["time"][11:16] for e in chat if e.get("from") == "P"}
    # !later 3m, and the world takes 3m: the message is at 09:03, not 09:06
    # !later 2m from 09:03, but the world takes 5m: the clock is past 09:05 and stays at 09:08
    # !time 10:00 and an instant world: 10:00
    assert sent == {"one": "09:03", "two": "09:08", "three": "10:00"}
    ticks = [l.split(" ", 1)[1] for l in (run / "interface.log").read_text().splitlines()
             if l.startswith("on_time")]
    # on_time gets the new time; mira.now() is still the time before the jump while it runs
    assert ticks == ["09:00 mira.now 09:00", "09:03 mira.now 09:00",
                     "09:05 mira.now 09:03", "10:00 mira.now 09:08"]
