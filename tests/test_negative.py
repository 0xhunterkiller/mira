# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""Interfaces and inputs that go wrong. Each test writes its own small interface file."""
import json
import signal
import subprocess
import sys
import time

import pytest

START = "!start_time 2027-01-04 09:00\n!user P\n"

HOOKS = """
@mira.reset
def wipe(): mira.log("hook reset")
@mira.on_start
def start(run): mira.log("hook on_start")
@mira.on_end
def end(run):
    mira.log("hook on_end")
    (run.folder / "saved.txt").write_text("saved")
"""

AGENT = """
@mira.call_agent
def talk(user, text, now): return "ok"
"""


def write(tmp_path, body, scenario):
    iface = tmp_path / "iface.py"
    iface.write_text("import mira\n" + body + "\nmira.run()\n")
    s = tmp_path / "s.mira"
    s.write_text(scenario)
    return iface, s


def run(tmp_path, body, scenario, stdin=""):
    iface, s = write(tmp_path, body, scenario)
    p = subprocess.run([sys.executable, str(iface), str(s), "--runs", str(tmp_path / "runs")],
                       input=stdin, capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout + p.stderr, folder(tmp_path)


def folder(tmp_path):
    runs = tmp_path / "runs"
    found = [f for f in runs.iterdir() if f.is_dir()] if runs.exists() else []
    return found[0] if found else None


def hooks(f):
    return [l.split()[1] for l in (f / "interface.log").read_text().splitlines() if l.startswith("hook ")]


def test_no_call_agent(tmp_path):
    code, screen, f = run(tmp_path, "@mira.action\ndef noop(): pass\n", START + "@noop\nP: hi\n")
    assert code == 1
    assert "line 4 sends the agent a message, but the interface has no @mira.call_agent function" in screen
    assert f is None


def test_no_call_agent_with_a_message_in_a_branch_or_you(tmp_path):
    body = "@mira.condition\ndef yes(): return True\n"
    code, screen, f = run(tmp_path, body, START + "!if yes\n!else\n    P: hidden\n!endif\n")
    assert code == 1 and "line 5 sends the agent a message" in screen and f is None
    code, screen, f = run(tmp_path, body, START + "!you P\n")
    assert code == 1 and "line 3 sends the agent a message" in screen


def test_no_call_agent_and_no_messages_runs(tmp_path):
    # A world on its own: actions, checks and time, with no agent to talk to.
    body = HOOKS + """
state = {}
@mira.action
def set(k, v): state[k] = v
@mira.condition
def has(k, v): return state.get(k) == v
"""
    scenario = "!mira 1.1\n!clock stepped\n" + START + "@set door | open\n!later 2h\n!expect has door | open\n"
    code, screen, f = run(tmp_path, body, scenario)
    assert code == 0, screen
    assert "warning" not in (f / "chat.jsonl").read_text()  # no "stepped clock with an agent" warning
    assert "score: 1/1" in screen
    assert hooks(f) == ["reset", "on_start", "on_end", "reset"]
    iface, s = write(tmp_path, body, scenario)
    p = subprocess.run([sys.executable, str(iface), str(s), "--check"], capture_output=True, text=True)
    assert p.returncode == 0 and "OK." in p.stdout


def test_missing_scenario_file(tmp_path):
    iface, _ = write(tmp_path, AGENT, START)
    p = subprocess.run([sys.executable, str(iface), str(tmp_path / "nope.mira")],
                       capture_output=True, text=True)
    assert p.returncode == 1
    assert "nope.mira" in p.stderr and "No such file" in p.stderr


def test_template_raises(tmp_path):
    body = AGENT + HOOKS + "@mira.template\ndef bad(): raise KeyError('missing')\n"
    code, screen, f = run(tmp_path, body, START + "P: first\nP: value {bad}\nP: never\n")
    assert code == 1
    assert "template {bad} failed" in screen
    sent = [json.loads(l).get("text") for l in (f / "chat.jsonl").read_text().splitlines()
            if json.loads(l).get("from") == "P"]
    assert sent == ["first"]
    assert hooks(f) == ["reset", "on_start", "on_end", "reset"]


def test_condition_raises(tmp_path):
    body = AGENT + HOOKS + "@mira.condition\ndef bad(): raise RuntimeError('cannot tell')\n"
    code, screen, f = run(tmp_path, body, START + "!if bad\nP: inside\n!endif\nP: never\n")
    assert code == 1
    assert "condition bad (line 3) failed" in screen
    assert "RuntimeError: cannot tell" in (f / "interface.log").read_text()
    assert hooks(f)[-2:] == ["on_end", "reset"]


def test_on_start_raises(tmp_path):
    body = AGENT + HOOKS.replace('def start(run): mira.log("hook on_start")',
                                 'def start(run): raise OSError("agent won\'t start")')
    code, screen, f = run(tmp_path, body, START + "P: never\n")
    assert code == 1
    assert "@on_start failed" in screen
    assert hooks(f) == ["reset", "reset"]  # nothing started, so nothing for on_end to save
    assert "@on_end" not in screen


def test_on_end_raises_still_resets(tmp_path):
    body = AGENT + HOOKS.replace('    (run.folder / "saved.txt").write_text("saved")',
                                 '    raise OSError("disk full")')
    code, screen, f = run(tmp_path, body, START + "P: hi\n")
    assert code == 1
    assert "@on_end failed" in screen
    assert hooks(f) == ["reset", "on_start", "on_end", "reset"]


def test_cleanup_failure_does_not_hide_the_first(tmp_path):
    body = """
@mira.call_agent
def talk(user, text, now): raise RuntimeError("agent down")
@mira.on_end
def end(run): raise OSError("disk full")
"""
    code, screen, f = run(tmp_path, body, START + "P: hi\n")
    assert code == 1
    assert "Stopped: @call_agent failed: RuntimeError('agent down')\n  then: @on_end failed: OSError('disk full')" \
        in screen


def test_sys_exit_in_interface_is_a_failure(tmp_path):
    body = HOOKS + """
import sys
@mira.call_agent
def talk(user, text, now): sys.exit(3)
"""
    code, screen, f = run(tmp_path, body, START + "P: hi\nP: never\n")
    assert code == 1
    assert "Stopped: @call_agent failed: SystemExit(3)" in screen
    chat = (f / "chat.jsonl").read_text()
    assert "SystemExit(3)" in chat and "never" not in chat
    assert hooks(f) == ["reset", "on_start", "on_end", "reset"]


def test_ctrl_c(tmp_path):
    # !you waits for typing; Ctrl-C there must still run on_end and reset.
    iface, s = write(tmp_path, AGENT + HOOKS, START + "P: before\n!you P\nP: never\n")
    p = subprocess.Popen([sys.executable, str(iface), str(s), "--runs", str(tmp_path / "runs")],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for _ in range(100):  # wait until it's asking for input
        f = folder(tmp_path)  # the folder exists a moment before chat.jsonl does
        if f and (f / "chat.jsonl").exists() and "!you P" in (f / "chat.jsonl").read_text():
            break
        time.sleep(0.05)
    time.sleep(0.2)
    p.send_signal(signal.SIGINT)
    out, _ = p.communicate(timeout=30)
    assert p.returncode == 130
    assert "Interrupted" in out
    assert hooks(f)[-2:] == ["on_end", "reset"]
    assert (f / "saved.txt").exists()
    assert "never" not in (f / "chat.jsonl").read_text()



@pytest.mark.parametrize("value", ["'no'", "1", "None", "[]"])
def test_condition_must_return_bool(tmp_path, value):
    body = AGENT + HOOKS + f"@mira.condition\ndef maybe(): return {value}\n"
    code, screen, f = run(tmp_path, body, START + "!if maybe\nP: inside\n!endif\n")
    assert code == 1
    assert "condition maybe (line 3) returned" in screen and "must return True or False" in screen
    assert hooks(f)[-2:] == ["on_end", "reset"]


@pytest.mark.parametrize("value", ["42", "{'reply': 'x'}", "mira.Reply(123)"])
def test_call_agent_must_return_str_none_or_reply(tmp_path, value):
    body = f"@mira.call_agent\ndef talk(u, t, n): return {value}\n" + HOOKS
    code, screen, f = run(tmp_path, body, START + "P: hi\nP: never\n")
    assert code == 1
    assert "@call_agent returned" in screen
    assert "never" not in (f / "chat.jsonl").read_text()
    assert hooks(f)[-2:] == ["on_end", "reset"]


def test_reply_without_text_is_no_reply(tmp_path):
    # str, None and Reply("...") are covered by the fake agent; Reply(None) isn't.
    body = "@mira.call_agent\ndef talk(u, t, n): return mira.Reply(None)\n"
    code, screen, _ = run(tmp_path, body, START + "P: hi\n")
    assert code == 0, screen


@pytest.mark.parametrize("value", ["52", "None", "{'qty': 52}", "3.5"])
def test_template_must_return_str(tmp_path, value):
    body = AGENT + HOOKS + f"@mira.template\ndef stock(): return {value}\n"
    code, screen, f = run(tmp_path, body, START + "P: there are {stock}\nP: never\n")
    assert code == 1
    assert "template {stock} returned" in screen and "must return str" in screen
    assert "there are" not in (f / "chat.jsonl").read_text()
    assert hooks(f)[-2:] == ["on_end", "reset"]


def test_describe_agent_is_saved_after_on_start(tmp_path):
    body = AGENT + HOOKS + """
@mira.describe_agent
def about():
    mira.log("hook describe_agent")
    return {"model": "fake-1", "temperature": 0.7, "tools": ["a", "b"]}
"""
    code, screen, f = run(tmp_path, body, START + "P: hi\n")
    assert code == 0, screen
    chat = [json.loads(l) for l in (f / "chat.jsonl").read_text().splitlines()]
    agent = [e for e in chat if "agent" in e]
    assert agent[0]["time"][:16] == chat[0]["time"][:16]
    assert agent == [{"time": agent[0]["time"],
                      "agent": {"model": "fake-1", "temperature": 0.7, "tools": ["a", "b"]}}]
    assert chat.index(agent[0]) < next(i for i, e in enumerate(chat) if e.get("from") == "P")
    assert hooks(f) == ["reset", "on_start", "describe_agent", "on_end", "reset"]
    assert "agent: model=fake-1, temperature=0.7, tools=['a', 'b']" in screen
    p = subprocess.run([sys.executable, "-m", "mira.replay", str(f)], capture_output=True, text=True)
    assert 'agent: model=fake-1  temperature=0.7  tools=["a", "b"]' in p.stdout


@pytest.mark.parametrize("value, expected", [
    ("'fake-1'", "a dict with str keys"),
    ("{1: 'x'}", "a dict with str keys"),
    ("{'when': {1, 2}}", "a dict that can be saved as JSON"),
])
def test_describe_agent_must_return_a_json_dict(tmp_path, value, expected):
    body = AGENT + HOOKS + f"@mira.describe_agent\ndef about(): return {value}\n"
    code, screen, f = run(tmp_path, body, START + "P: hi\n")
    assert code == 1
    assert "@describe_agent returned" in screen and expected in screen
    assert hooks(f) == ["reset", "on_start", "on_end", "reset"]  # on_end still saves what there was


def test_no_describe_agent_no_record(tmp_path):
    code, screen, f = run(tmp_path, AGENT + HOOKS, START + "P: hi\n")
    assert code == 0
    assert not any("agent" in json.loads(l) for l in (f / "chat.jsonl").read_text().splitlines())
