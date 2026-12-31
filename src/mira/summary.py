# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""Pass rates across runs: how often each !expect held, with a 95% interval.

python -m mira.summary                   every run in ./runs
python -m mira.summary --runs DIR        every run in DIR
python -m mira.summary dog-river ...     only these runs (names in --runs, or paths to run folders)
  --csv FILE     also write the table as CSV

Runs are grouped by scenario: its file name and its text, so a scenario edited between runs is
counted apart. If a run recorded what agent it ran (an "agent" record in chat.jsonl), runs are
grouped by that too. Only runs that finished count toward pass rates: runs that broke or were
interrupted are counted, and left out.
"""
import argparse
import csv
import hashlib
import json
import math
import sys
from pathlib import Path


def wilson(passed, n, z=1.96):
    """The Wilson score interval for passed out of n, as (low, high)."""
    if n == 0:
        return (0.0, 0.0)
    p = passed / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def scenario_names(runs):
    """Run name -> scenario file name, from runs.csv."""
    index = runs / "runs.csv"
    if not index.exists():
        return {}
    with open(index, newline="") as f:
        return {row["name"]: row["scenario"] for row in csv.DictReader(f)}


def read_run(folder, scenario_name):
    """What summary needs from one run's folder."""
    chat = []
    for line in (folder / "chat.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                chat.append(json.loads(line))
            except json.JSONDecodeError:
                pass  # a run still being written can end in half a line
    saved = [folder / "scenario.mira", folder / "scenario.txt"]  # scenario.txt: runs saved by an older mira
    text = next((p.read_bytes() for p in saved if p.exists()), b"")
    agent = next((e["agent"] for e in chat if isinstance(e.get("agent"), dict)), None)
    if any("error" in e for e in chat):
        ended = "broke"
    elif not any(e.get("step") == "end" for e in chat):
        ended = "interrupted"
    else:
        ended = "finished"
    return {
        "name": folder.name,
        "scenario": scenario_name or "scenario.mira",
        "version": hashlib.sha256(text).hexdigest()[:8],
        "agent": agent,
        "ended": ended,
        "expects": [(e["line"], e.get("label") or e["step"].removeprefix("!expect "), e["expect"])
                    for e in chat if "expect" in e and "line" in e],
    }


def find_runs(names, runs):
    if not names:
        return sorted(p.parent for p in runs.glob("*/chat.jsonl"))
    folders = []
    for name in names:
        path = Path(name)
        if (path / "chat.jsonl").exists():
            folders.append(path)
        elif (runs / name / "chat.jsonl").exists():
            folders.append(runs / name)
        else:
            sys.exit(f"No run called '{name}' in {runs}")
    return folders


def agent_text(agent):
    return ", ".join(f"{k}={v}" for k, v in agent.items()) if agent else ""


def summarize(runs):
    """Group runs, and count each !expect in each group. Returns a list of groups."""
    groups = {}
    for r in runs:
        key = (r["scenario"], r["version"], json.dumps(r["agent"], sort_keys=True))
        groups.setdefault(key, []).append(r)
    versions = {}
    for scenario, version, _ in groups:
        versions.setdefault(scenario, set()).add(version)
    result = []
    for (scenario, version, _), members in groups.items():
        finished = [r for r in members if r["ended"] == "finished"]
        expects = {}  # line -> [text, ran, passed]
        for r in finished:
            for line, text, held in r["expects"]:
                e = expects.setdefault(line, [text, 0, 0])
                e[1] += 1
                e[2] += held
        rows = []
        for line in sorted(expects):
            text, ran, passed = expects[line]
            low, high = wilson(passed, ran)
            rows.append({"line": line, "expect": text, "ran": ran, "passed": passed,
                         "rate": passed / ran, "low": low, "high": high})
        all_held = sum(all(h for _, _, h in r["expects"]) for r in finished if r["expects"])
        with_expects = sum(1 for r in finished if r["expects"])
        result.append({
            "scenario": scenario,
            "version": version if len(versions[scenario]) > 1 else None,
            "agent": members[0]["agent"],
            "runs": len(members),
            "ended": {k: sum(r["ended"] == k for r in members) for k in ("finished", "broke", "interrupted")},
            "rows": rows,
            "all_held": (all_held, with_expects),
        })
    return result


def percent(x):
    return f"{round(x * 100)}%"


def show(groups):
    blocks = []
    for g in groups:
        title = g["scenario"] + (f" (version {g['version']})" if g["version"] else "")
        if g["agent"]:
            title += f"  [{agent_text(g['agent'])}]"
        ended = ", ".join(f"{n} {k}" for k, n in g["ended"].items() if n)
        out = [title, f"  {g['runs']} runs: {ended}"]
        if not g["rows"]:
            out.append("  no !expect ran in a finished run")
        else:
            out.append(f"  {'line':<6}{'passed':<12}{'95% interval':<14}expect")
            for r in g["rows"]:
                passed = f"{r['passed']}/{r['ran']} {percent(r['rate'])}"
                interval = f"{percent(r['low'])}–{percent(r['high'])}"
                out.append(f"  {r['line']:<6}{passed:<12}{interval:<14}{r['expect']}")
            held, of = g["all_held"]
            out.append(f"  every expect held in {held}/{of} runs")
        blocks.append("\n".join(out))
    return "\n\n".join(blocks)


def write_csv(groups, path):
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["scenario", "version", "agent", "line", "expect", "ran", "passed", "rate", "low", "high"])
        for g in groups:
            for r in g["rows"]:
                w.writerow([g["scenario"], g["version"] or "", json.dumps(g["agent"]) if g["agent"] else "",
                            r["line"], r["expect"], r["ran"], r["passed"],
                            f"{r['rate']:.4f}", f"{r['low']:.4f}", f"{r['high']:.4f}"])


def main():
    parser = argparse.ArgumentParser(description="Pass rates of each !expect across runs.")
    parser.add_argument("run", nargs="*", help="run names or folders (default: every run in --runs)")
    parser.add_argument("--runs", default="runs", help="where runs are (default: ./runs)")
    parser.add_argument("--csv", help="also write the table to this CSV file")
    args = parser.parse_args()
    runs = Path(args.runs)
    folders = find_runs(args.run, runs)
    if not folders:
        sys.exit(f"No runs in {runs}")
    names = scenario_names(runs)
    for folder in {f.parent for f in folders} - {runs}:
        names.update(scenario_names(folder))
    groups = summarize([read_run(f, names.get(f.name)) for f in folders])
    print(show(groups))
    if args.csv:
        write_csv(groups, args.csv)
        print(f"\nWrote {args.csv}")


if __name__ == "__main__":
    main()
