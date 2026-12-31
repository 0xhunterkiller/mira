# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""python -m mira.summary: pass rates across runs."""
import csv
import json
import subprocess
import sys

from conftest import FAKE

from mira.summary import wilson

SCENARIO = """!mira 1.0
!start_time 2027-01-04 09:00
!user Priya
@set color | red
!expect "is red" flag color | red
!expect flag color | blue
"""


def fake_run(runs, name, expects, ended="finished", scenario="s.mira", text=SCENARIO, agent=None):
    """A run folder written by hand, as mira would have."""
    folder = runs / name
    folder.mkdir(parents=True)
    (folder / "scenario.mira").write_text(text)
    chat = [{"time": "t", "step": "start"}]
    if agent:
        chat.append({"time": "t", "agent": agent})
    for line, held, label in expects:
        chat.append({"time": "t", "step": f"!expect cond {line}", "expect": held, "line": line,
                     **({"label": label} if label else {})})
    if ended == "broke":
        chat.append({"time": "t", "error": "@call_agent failed"})
    if ended != "interrupted":
        chat.append({"time": "t", "step": "end"})
    (folder / "chat.jsonl").write_text("".join(json.dumps(e) + "\n" for e in chat))
    index = runs / "runs.csv"
    new = not index.exists()
    with open(index, "a", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        if new:
            w.writerow(["started", "name", "scenario"])
        w.writerow(["2027-01-01T00:00:00+00:00", name, scenario])


def summary(runs, *extra):
    p = subprocess.run([sys.executable, "-m", "mira.summary", "--runs", str(runs), *extra],
                       capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout + p.stderr


def test_wilson():
    low, high = wilson(7, 10)
    assert round(low, 3) == 0.397 and round(high, 3) == 0.892
    assert wilson(0, 10)[0] == 0.0 and wilson(10, 10)[1] == 1.0
    assert wilson(0, 0) == (0.0, 0.0)


def test_pass_rates_and_broken_runs(tmp_path):
    runs = tmp_path / "runs"
    fake_run(runs, "a-a", [(5, True, "is red"), (6, True, None)])
    fake_run(runs, "b-b", [(5, True, "is red"), (6, False, None)])
    fake_run(runs, "c-c", [(5, False, "is red"), (6, False, None)])
    fake_run(runs, "d-d", [(5, True, "is red")], ended="broke")
    fake_run(runs, "e-e", [], ended="interrupted")
    code, out = summary(runs, "--csv", str(tmp_path / "out.csv"))
    assert code == 0, out
    assert "s.mira\n  5 runs: 3 finished, 1 broke, 1 interrupted" in out
    assert "5     2/3 67%" in out and "is red" in out
    assert "6     1/3 33%" in out and "cond 6" in out
    assert "every expect held in 1/3 runs" in out
    rows = list(csv.DictReader(open(tmp_path / "out.csv")))
    assert [(r["line"], r["ran"], r["passed"]) for r in rows] == [("5", "3", "2"), ("6", "3", "1")]


def test_groups_by_scenario_version_and_agent(tmp_path):
    runs = tmp_path / "runs"
    fake_run(runs, "a-a", [(5, True, None)], agent={"model": "m1"})
    fake_run(runs, "b-b", [(5, False, None)], agent={"model": "m2"})
    fake_run(runs, "c-c", [(5, True, None)], text=SCENARIO + "# edited\n")
    code, out = summary(runs)
    assert code == 0, out
    assert "[model=m1]" in out and "[model=m2]" in out
    assert out.count("(version ") == 3  # one scenario name, two texts: versions are shown
    assert out.count("1 runs: 1 finished") == 3


def test_only_named_runs(tmp_path):
    runs = tmp_path / "runs"
    fake_run(runs, "a-a", [(5, True, None)])
    fake_run(runs, "b-b", [(5, False, None)])
    code, out = summary(runs, "a-a")
    assert "1/1 100%" in out
    code, out = summary(runs, "nope")
    assert code == 1 and "No run called 'nope'" in out


def test_no_runs(tmp_path):
    code, out = summary(tmp_path / "runs")
    assert code == 1 and "No runs in" in out


def test_real_runs(tmp_path):
    runs = tmp_path / "runs"
    scenario = tmp_path / "s.mira"
    scenario.write_text(SCENARIO)
    for _ in range(2):
        subprocess.run([sys.executable, str(FAKE), str(scenario), "--runs", str(runs)],
                       capture_output=True, text=True, timeout=60)
    code, out = summary(runs)
    assert code == 0, out
    assert "s.mira\n  2 runs: 2 finished" in out
    assert "5     2/2 100%" in out and "is red" in out
    assert "6     0/2 0%" in out and "flag color | blue" in out


def test_runs_from_before_the_mira_extension(tmp_path):
    runs = tmp_path / "runs"
    fake_run(runs, "a-a", [(5, True, None)])
    fake_run(runs, "b-b", [(5, True, None)])
    (runs / "b-b" / "scenario.mira").rename(runs / "b-b" / "scenario.txt")  # saved by an older mira
    code, out = summary(runs)
    assert code == 0, out
    assert "2 runs: 2 finished" in out and "(version " not in out  # same text: one group
