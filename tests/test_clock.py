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
    (tmp_path / "s.mira").write_text(SCENARIO)
    p = subprocess.run([sys.executable, str(tmp_path / "iface.py"), str(tmp_path / "s.mira"),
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


# --- !clock stepped: the clock moves only on !time and !later ---

SLOW = """
import time
import mira

@mira.call_agent
def talk(user, text, now):
    time.sleep(1.1)  # real time passes while the agent works...
    return "ok"

@mira.on_time
def tick(now):
    time.sleep(1.1)  # ...and while the world steps forward
    mira.log(f"on_time {now:%H:%M:%S}")

mira.run()
"""

STEPPED = """!mira 1.1
!clock stepped
!start_time 2027-01-04 09:00 UTC
!user P
P: one
!later 3m
P: two
"""


def run(tmp_path, interface, scenario, *extra):
    (tmp_path / "iface.py").write_text(interface)
    (tmp_path / "s.mira").write_text(scenario)
    p = subprocess.run([sys.executable, str(tmp_path / "iface.py"), str(tmp_path / "s.mira"),
                        "--runs", str(tmp_path / "runs"), *extra], capture_output=True, text=True, timeout=60)
    runs = [f for f in (tmp_path / "runs").iterdir() if f.is_dir()] if (tmp_path / "runs").exists() else []
    chat = [json.loads(l) for l in (runs[0] / "chat.jsonl").read_text().splitlines()] if runs else []
    return p.returncode, p.stdout + p.stderr, chat


def test_stepped_clock_ignores_real_time(tmp_path):
    code, screen, chat = run(tmp_path, SLOW, STEPPED)
    assert code == 0, screen
    # every message and reply is exactly at the scenario's times, however long things took
    said = [(e["from"], e["time"][11:19]) for e in chat if "from" in e]
    assert said == [("P", "09:00:00"), ("agent", "09:00:00"), ("P", "09:03:00"), ("agent", "09:03:00")]
    assert [e.get("clock") for e in chat if e.get("step") == "start"] == ["stepped"]
    assert not any("has already passed" in e.get("warning", "") for e in chat)


def test_stepped_clock_with_an_agent_warns(tmp_path):
    code, screen, chat = run(tmp_path, SLOW, STEPPED)
    text = "!clock stepped with an agent (@mira.call_agent): time won't pass while it works"
    assert any(e.get("warning", "").startswith(text) for e in chat)
    assert f"⚠ {text}" in screen
    code, screen, _ = run(tmp_path, SLOW, STEPPED, "--check")
    assert code == 0 and text in screen and "OK. Language 1.1, stepped clock, starts" in screen


def test_realtime_is_the_default(tmp_path):
    code, screen, chat = run(tmp_path, SLOW, STEPPED.replace("!clock stepped\n", ""))
    assert code == 0, screen
    assert [e.get("clock") for e in chat if e.get("step") == "start"] == ["realtime"]
    # the agent's 1.1 s shows: its reply is stamped after the message
    replies = [e["time"][11:19] for e in chat if e.get("from") == "agent"]
    assert replies[0] > "09:00:00"
    assert not any("!clock stepped" in e.get("warning", "") for e in chat)
