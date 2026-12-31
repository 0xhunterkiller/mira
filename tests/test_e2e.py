# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""Whole runs: the fake interface in its own process, through mira.run()."""
import csv
import json
import subprocess
import sys

import pytest


def test_basic_messages(run_scenario):
    r = run_scenario("basic.mira")
    assert r.code == 0, r.screen
    assert r.messages() == [
        ("Priya", "agent", "hello"),
        ("agent", "Priya", "echo: hello @ 09:00"),
        ("Priya", "agent", "please stay silent"),
        ("agent", "Priya", None),
        ("Priya", "agent", "tell Arjun the stock is low"),
        ("agent", "Priya", "told Arjun"),
    ]
    assert r.chat[0]["time"] == "2027-01-04T09:00:00+05:30"
    assert "expects:" not in r.screen  # no !expect, no table


def test_run_folder_contents(run_scenario):
    r = run_scenario("basic.mira")
    names = {p.name for p in r.folder.iterdir()}
    assert names == {"scenario.mira", "interface.py", "chat.jsonl", "interface.log", "saved.txt"}
    assert r.folder.name.count("-") >= 1  # a coolname like dog-river
    rows = list(csv.reader(open(r.folder.parent / "runs.csv")))
    assert rows[0] == ["started", "name", "scenario"]
    assert rows[1][1:] == [r.folder.name, "basic.mira"]


def test_hooks_run_in_order(run_scenario):
    r = run_scenario("basic.mira")
    hooks = [l.split()[1] for l in r.log.splitlines() if l.startswith("hook ")]
    assert hooks == ["reset", "on_start", "on_time", "on_end", "reset"]
    assert "users=Priya,Arjun" in r.log


def test_prints_go_to_log_and_screen(run_scenario):
    r = run_scenario("basic.mira")
    assert "agent got from Priya: hello" in r.log
    assert "agent got from Priya: hello" in r.screen


def test_branches(run_scenario):
    r = run_scenario("branches.mira")
    assert r.code == 0, r.screen
    said = [text for who, _, text in r.messages() if who == "Priya"]
    assert said == ["red branch", "nested, size is not big", "blue else", "after all blocks"]
    ifs = [(e["step"], e["result"]) for e in r.chat if "result" in e]
    assert ifs == [("!if flag color | red", True), ("!if not flag size | big", True),
                   ("!if flag color | red", False), ("!if not flag color | blue", False)]


def test_expect_all_pass(run_scenario):
    r = run_scenario("expect.mira")  # its first !expect takes a template: filled in before the check
    assert r.code == 0, r.screen
    expects = [(e["step"], e["expect"], e["line"], e.get("label")) for e in r.chat if "expect" in e]
    assert expects == [("!expect flag color | red", True, 6, None),
                       ("!expect not flag color | blue", True, 7, "not blue")]
    assert "!expect flag color | red → ✓" in r.screen
    assert '!expect "not blue" not flag color | blue → ✓' in r.screen
    assert "expects:\n  ✓  line 6    flag color | red\n  ✓  line 7    not blue\nscore: 2/2" in r.screen
    assert [t for who, _, t in r.messages() if who == "Priya"] == ["still here"]
    p = subprocess.run([sys.executable, "-m", "mira.replay", r.folder.name, "--runs", str(r.folder.parent)],
                       capture_output=True, text=True)
    assert '!expect "not blue" not flag color | blue → ✓' in p.stdout


def test_expect_failure_carries_on_and_exits_2(run_scenario):
    r = run_scenario("""!start_time 2027-01-04 09:00
!user Priya
@set color | red
!expect flag color | blue
!expect not flag color | red
!expect flag color | red
Priya: after the expects
""")
    assert r.code == 2, r.screen
    assert [e["expect"] for e in r.chat if "expect" in e] == [False, False, True]
    assert "!expect flag color | blue → ✗ (line 4)" in r.screen
    assert "  ✗  line 4    flag color | blue\n  ✗  line 5    not flag color | red\n" in r.screen
    assert "score: 1/3" in r.screen
    assert ("Priya", "agent", "after the expects") in r.messages()
    assert "Done:" in r.screen
    p = subprocess.run([sys.executable, "-m", "mira.replay", r.folder.name, "--runs", str(r.folder.parent)],
                       capture_output=True, text=True)
    assert "!expect flag color | blue → ✗ (line 4)" in p.stdout
    assert "!expect flag color | red → ✓" in p.stdout
    assert "expects:\n  ✗  line 4    flag color | blue" in p.stdout and "score: 1/3" in p.stdout


def test_expect_in_skipped_branch_is_not_counted(run_scenario):
    r = run_scenario("""!start_time 2027-01-04 09:00
!user Priya
@set color | red
!if flag color | blue
    !expect flag color | blue
!else
    !expect flag color | red
!endif
""")
    assert r.code == 0, r.screen
    assert [(e["line"], e["expect"]) for e in r.chat if "expect" in e] == [(7, True)]
    assert "score: 1/1" in r.screen and "line 5 " not in r.screen


def test_broken_run_with_failed_expect_exits_1_and_shows_summary(run_scenario):
    r = run_scenario("""!start_time 2027-01-04 09:00
!user Priya
!expect flag color | red
@boom
""")
    assert r.code == 1, r.screen
    assert "  ✗  line 3    flag color | red\nscore: 0/1" in r.screen
    assert r.screen.index("score:") < r.screen.index("Stopped:")


def test_templates(run_scenario):
    r = run_scenario("templates.mira")
    assert r.code == 0, r.screen
    said = [text for who, to, text in r.messages() if to == "agent"]
    assert said == ["flag is nothing", "tell Priya a+b too", "it is Monday 09:00 and I am Priya",
                    'json {"a": 1}', "x+y and p | q+r", "note is call me | urgent"]
    told = [e for e in r.chat if e.get("text") == "told Priya"][0]  # the template went into the message
    assert told["extras"]["trace"][0]["args"] == {"name": "Priya", "text": "a+b too"}


def test_time(run_scenario):
    r = run_scenario("time.mira")
    replies = [(e["time"], e["text"]) for e in r.chat if e.get("from") == "agent"]
    assert [t[:16] for t, _ in replies] == ["2027-01-04T09:00", "2027-01-05T10:30", "2027-01-05T12:00",
                                            "2027-01-10T16:45"]
    assert [text for _, text in replies] == ["echo: day 0 @ 09:00", "echo: day 1 @ 10:30",
                                             "echo: a bit later @ 12:00", "echo: day 6 @ 16:45"]
    # on_time: once at the start and for each jump; +0d 09:00 right after the start isn't one
    ticks = [l for l in r.log.splitlines() if l.startswith("hook on_time")]
    assert ticks == ["hook on_time 2027-01-04 09:00", "hook on_time 2027-01-05 10:30",
                     "hook on_time 2027-01-05 12:00", "hook on_time 2027-01-10 16:45"]
    assert "!later 1h30m" in r.steps()
    assert not any("warning" in e for e in r.chat)


def test_clock_never_goes_back(run_scenario):
    r = run_scenario("""!mira 1.0
!start_time 2027-01-04 09:00 UTC
!user Priya
!time +1d 10:30
Priya: take an hour
!time +1d 11:00
Priya: earlier
""")
    assert r.code == 0, r.screen
    warnings = [e["warning"] for e in r.chat if "warning" in e]
    # The slow reply has already carried the clock to 11:30, past the !time 11:00: --check can't
    # know that, so it's a warning at run time
    assert warnings == ["!time 2027-01-05 11:00 (line 6) has already passed: the clock is at "
                        "2027-01-05 11:30 and only moves forward, so the run carries on late"]
    assert "⚠ !time 2027-01-05 11:00 (line 6)" in r.screen
    # Priya's second message carries on at 11:30, not back at 11:00, and on_time isn't called for it
    assert [m["time"][:16] for m in r.chat if m.get("text") == "earlier"] == ["2027-01-05T11:30"]
    assert [l for l in r.log.splitlines() if l.startswith("hook on_time")][-1] == "hook on_time 2027-01-05 10:30"
    p = subprocess.run([sys.executable, "-m", "mira.replay", r.folder.name, "--runs", str(r.folder.parent)],
                       capture_output=True, text=True)
    assert "⚠ !time 2027-01-05 11:00 (line 6)" in p.stdout


def test_agent_failure_stops_run_but_saves(run_scenario):
    r = run_scenario("failure.mira")
    assert r.code == 1
    assert "Stopped: @call_agent failed" in r.screen
    said = [text for who, to, text in r.messages() if to == "agent"]
    assert said == ["first", "please fail now"]  # "never sent" wasn't
    assert any("error" in e for e in r.chat)
    assert r.steps()[-1] == "end"
    assert "RuntimeError: the agent fell over" in r.log  # the traceback
    hooks = [l.split()[1] for l in r.log.splitlines() if l.startswith("hook ")]
    assert hooks[-2:] == ["on_end", "reset"]
    assert (r.folder / "saved.txt").read_text().startswith("flags=[('reached', 'yes')]")


def test_failing_action(run_scenario):
    r = run_scenario("!start_time 2027-01-04 09:00\n!user Priya\n@boom\nPriya: never\n")
    assert r.code == 1
    assert "@boom (line 3) failed" in r.screen
    assert r.messages() == []


def test_you(run_scenario):
    r = run_scenario("you.mira", stdin="hi from me\nsecond\n\n")
    assert r.code == 0, r.screen
    said = [(who, text) for who, to, text in r.messages() if to == "agent"]
    assert said == [("Priya", "before"), ("Sam", "hi from me"), ("Sam", "second"), ("Priya", "after")]


def test_you_ends_at_end_of_input(run_scenario):
    r = run_scenario("you.mira", stdin="only line")
    assert r.code == 0, r.screen
    assert [t for _, to, t in r.messages() if to == "agent"] == ["before", "only line", "after"]


def test_check_does_not_run(run_scenario):
    r = run_scenario("basic.mira", "--check")
    assert r.code == 0
    assert "OK" in r.screen
    assert r.folder is None


def test_bad_scenario_fails_before_running(run_scenario):
    r = run_scenario("!start_time 2027-01-04 09:00\n!user Priya\nPriya: hi\n@nope\n")
    assert r.code == 1
    assert "line 4: no @mira.action called 'nope'" in r.screen
    assert r.folder is None  # nothing ran, so no run folder


def test_replay_shows_everything(run_scenario, tmp_path):
    import subprocess, sys
    r = run_scenario("branches.mira")
    p = subprocess.run([sys.executable, "-m", "mira.replay", r.folder.name, "--runs", str(r.folder.parent)],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    out = p.stdout
    assert f"▶ {r.folder.name}" in out
    assert "⚙ @set color | red" in out
    assert "!if flag color | red → yes" in out
    assert "!if not flag color | blue → no" in out
    assert "Priya: red branch" in out
    assert "agent → Priya: echo: red branch @ 09:00" in out
    assert "WRONG" not in out


def test_replay_latest_and_missing(run_scenario):
    import subprocess, sys
    r = run_scenario("basic.mira")
    p = subprocess.run([sys.executable, "-m", "mira.replay", "--runs", str(r.folder.parent)],
                       capture_output=True, text=True)
    assert r.folder.name in p.stdout and "(no reply to Priya)" in p.stdout
    assert "🔧 send_message" in p.stdout and "the stock is low" in p.stdout
    p = subprocess.run([sys.executable, "-m", "mira.replay", "nope", "--runs", str(r.folder.parent)],
                       capture_output=True, text=True)
    assert p.returncode == 1 and "No run called 'nope'" in p.stderr


def test_reply_extras_saved_and_replayed(run_scenario):
    import subprocess, sys
    r = run_scenario("meta.mira")
    assert r.code == 0, r.screen
    first = [e for e in r.chat if e.get("from") == "agent"][0]
    assert first["extras"] == {"trace": [{"thinking": "thinking about with extras please"},
                                         {"tool_call": "lookup", "args": {"q": "with extras please"},
                                          "result": "found"},
                                         {"thinking": "second thought"},
                                         {"retry": "model busy"}],
                               "tokens": 42}
    p = subprocess.run([sys.executable, "-m", "mira.replay", r.folder.name, "--runs", str(r.folder.parent)],
                       capture_output=True, text=True)
    out = p.stdout
    assert "thinking about with extras please" in out and "│ found" in out and "tokens=42" in out
    # in the order the trace has them, then the reply, then the rest of extras
    order = [out.index(s) for s in ("thinking about with extras please", "🔧 lookup", "second thought",
                                    '{"retry": "model busy"}', "agent → Priya: extras reply", "tokens=42")]
    assert order == sorted(order)


def test_plain_replies_have_no_extras(run_scenario):
    r = run_scenario("basic.mira")
    told = [e for e in r.chat if e.get("text") == "told Arjun"][0]
    assert told["extras"]["trace"][0]["tool_call"] == "send_message"
    plain = [e for e in r.chat if e.get("from") == "agent" and e is not told]
    assert plain and not any("extras" in e for e in plain)


@pytest.mark.parametrize("text, error", [
    ("bad extras", "a Reply whose extras can be saved as JSON"),
    ("list extras", "a Reply whose extras is a dict"),
])
def test_bad_extras_stop_the_run(run_scenario, text, error):
    r = run_scenario(f"!start_time 2027-01-04 09:00\n!user P\nP: {text}\nP: never\n")
    assert r.code == 1
    assert error in r.screen
    assert "never" not in (r.folder / "chat.jsonl").read_text()


def test_language_recorded_and_no_warning_with_mira_line(run_scenario):
    r = run_scenario("basic.mira")
    assert r.code == 0, r.screen
    assert [e.get("language") for e in r.chat if e.get("step") == "start"] == ["1.0"]
    assert not any("warning" in e for e in r.chat)
    assert "!mira" not in r.screen


def test_no_mira_line_warns_and_runs_as_1_0(run_scenario):
    r = run_scenario("!start_time 2027-01-04 09:00\n!user Priya\nPriya: hi\n")
    assert r.code == 0, r.screen
    text = "no !mira line: read as language 1.0. Add !mira 1.0 (or later) as the first line"
    assert [e["warning"] for e in r.chat if "warning" in e] == [text]
    assert f"⚠ {text}" in r.screen
    assert [e.get("language") for e in r.chat if e.get("step") == "start"] == ["1.0"]
    assert ("Priya", "agent", "hi") in r.messages()
    p = subprocess.run([sys.executable, "-m", "mira.replay", r.folder.name, "--runs", str(r.folder.parent)],
                       capture_output=True, text=True)
    assert f"⚠ {text}" in p.stdout


def test_check_shows_language(run_scenario):
    r = run_scenario("basic.mira", "--check")
    assert r.code == 0 and "OK. Language 1.0, realtime clock, starts" in r.screen and "⚠" not in r.screen
    r = run_scenario("!start_time 2027-01-04 09:00\n!user Priya\nPriya: hi\n", "--check")
    assert r.code == 0 and "⚠" in r.screen and "no !mira line" in r.screen and "OK. Language 1.0" in r.screen


def test_newer_language_stops_before_running(run_scenario):
    r = run_scenario("!mira 1.9\n!start_time 2027-01-04 09:00\n!user Priya\nPriya: hi\n")
    assert r.code == 1 and r.folder is None
    assert "line 1: the scenario is written for language 1.9, but this mira" in r.screen
    assert "pip install -U mira-scenarios" in r.screen


def test_repeat_runs_each_in_its_own_folder(tmp_path):
    from conftest import FAKE, SCENARIOS
    runs = tmp_path / "runs"
    p = subprocess.run([sys.executable, str(FAKE), str(SCENARIOS / "basic.mira"), "--runs", str(runs),
                        "--repeat", "3"], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
    folders = sorted(f for f in runs.iterdir() if f.is_dir())
    assert len(folders) == 3
    starts = []
    for f in folders:
        chat = [json.loads(line) for line in (f / "chat.jsonl").read_text().splitlines()]
        starts.append(chat[0]["repeat"])
        hooks = [line.split()[1] for line in (f / "interface.log").read_text().splitlines()
                 if line.startswith("hook ")]
        assert hooks == ["reset", "on_start", "on_time", "on_end", "reset"]  # every run starts clean
    assert sorted(starts) == [[1, 3], [2, 3], [3, 3]]
    assert "=== run 3 of 3 ===" in p.stdout
    assert "3 of 3 runs: 3 every expect held" in p.stdout
    rows = list(csv.reader(open(runs / "runs.csv")))
    assert len(rows) == 4  # the header and one line per run


def test_repeat_exit_code_is_the_worst_run(run_scenario, tmp_path):
    from conftest import FAKE
    scenario = tmp_path / "s.mira"
    scenario.write_text("!mira 1.0\n!start_time 2027-01-04 09:00\n!user Priya\n@set color | red\n"
                        "!expect flag color | blue\n")
    p = subprocess.run([sys.executable, str(FAKE), str(scenario), "--runs", str(tmp_path / "runs"),
                        "--repeat", "2"], capture_output=True, text=True, timeout=60)
    assert p.returncode == 2
    assert "2 of 2 runs: 2 an expect failed" in p.stdout
    scenario.write_text("!mira 1.0\n!start_time 2027-01-04 09:00\n!user Priya\n@boom\n")
    p = subprocess.run([sys.executable, str(FAKE), str(scenario), "--runs", str(tmp_path / "runs2"),
                        "--repeat", "2"], capture_output=True, text=True, timeout=60)
    assert p.returncode == 1
    assert "2 of 2 runs: 2 broke" in p.stdout  # a broken run doesn't stop the next one


def test_single_run_has_no_repeat_field(run_scenario):
    r = run_scenario("basic.mira")
    assert "repeat" not in r.chat[0]
    assert "=== run" not in r.screen


def test_repeat_must_be_positive(run_scenario):
    r = run_scenario("basic.mira", "--repeat", "0")
    assert r.code == 2 and "--repeat must be 1 or more" in r.screen


STOPS = """!mira 1.0
!start_time 2027-01-04 09:00
!user Priya
@set color | red
!expect "first" flag color | blue
Priya: still going
!expect "second" flag color | red
"""


def test_failed_expect_carries_on_by_default(run_scenario):
    r = run_scenario(STOPS)
    assert r.code == 2
    assert ("Priya", "agent", "still going") in r.messages()
    assert [e["expect"] for e in r.chat if "expect" in e] == [False, True]


def test_stop_on_fail_ends_the_run_at_the_first_failed_expect(run_scenario):
    r = run_scenario(STOPS, "--stop-on-fail")
    assert r.code == 2, r.screen
    assert ("Priya", "agent", "still going") not in r.messages()
    assert [e["expect"] for e in r.chat if "expect" in e] == [False]
    assert any("stopped at the first failed !expect (line 5)" in e.get("warning", "") for e in r.chat)
    assert r.steps()[-1] == "end"
    hooks = [line.split()[1] for line in r.log.splitlines() if line.startswith("hook ")]
    assert hooks[-2:] == ["on_end", "reset"]  # on_end still saves the run
    assert (r.folder / "saved.txt").exists()
    assert "Stopped: stopped at the first failed !expect (line 5)" in r.screen
    assert "expects:\n  ✗  line 5    first\nscore: 0/1" in r.screen


def test_stop_on_fail_passes_when_every_expect_holds(run_scenario):
    r = run_scenario(STOPS.replace("flag color | blue", "flag color | red"), "--stop-on-fail")
    assert r.code == 0, r.screen
    assert ("Priya", "agent", "still going") in r.messages()


def test_stop_on_fail_skips_the_remaining_repeats(tmp_path):
    from conftest import FAKE
    scenario = tmp_path / "s.mira"
    scenario.write_text(STOPS)
    runs = tmp_path / "runs"
    p = subprocess.run([sys.executable, str(FAKE), str(scenario), "--runs", str(runs), "--repeat", "3",
                        "--stop-on-fail"], capture_output=True, text=True, timeout=60)
    assert p.returncode == 2
    assert len([f for f in runs.iterdir() if f.is_dir()]) == 1
    assert "1 of 3 runs: 1 an expect failed" in p.stdout


def test_replay_reads_runs_saved_before_extras(tmp_path):
    # Runs saved before Reply(text, extras) had thinking, tool_calls and meta on the reply, and
    # sent messages as lines of their own: replay still shows them.
    folder = tmp_path / "old-run"
    folder.mkdir()
    chat = [
        {"time": "2027-01-04T09:00:00+05:30", "step": "start"},
        {"time": "2027-01-04T09:00:00+05:30", "from": "Priya", "to": "agent", "text": "hi"},
        {"time": "2027-01-04T09:00:00+05:30", "from": "agent", "to": "Arjun", "text": "heads up"},
        {"time": "2027-01-04T09:00:00+05:30", "from": "agent", "to": "Priya", "text": "hello",
         "thinking": ["an old thought"], "tool_calls": [{"name": "lookup", "args": {}, "result": "ok"}],
         "meta": {"tokens": 7}},
        {"time": "2027-01-04T09:00:00+05:30", "step": "end"},
    ]
    (folder / "chat.jsonl").write_text("".join(json.dumps(e) + "\n" for e in chat))
    p = subprocess.run([sys.executable, "-m", "mira.replay", str(folder)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    for shown in ("agent → Arjun: heads up", "an old thought", "🔧 lookup", "agent → Priya: hello", "tokens=7"):
        assert shown in p.stdout
