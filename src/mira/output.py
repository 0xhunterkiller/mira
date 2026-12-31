# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""A run's folder:

  runs/runs.csv              started, name, scenario: one line per run
  runs/<name>/               a name like dog-river
    scenario.mira            the scenario that ran
    interface.py             the interface that ran
    chat.jsonl               messages, replies and steps, in order, with the scenario time
    interface.log            what the interface printed or passed to mira.log, and tracebacks
    (anything @on_end saves)

Everything is saved as it is, including whatever the agent was sent.
"""
import csv
import json
import shutil
from datetime import datetime
from pathlib import Path

from coolname import generate_slug


def new_name(runs):
    for _ in range(100):
        name = generate_slug(2)
        if not (runs / name).exists():
            return name
    raise RuntimeError(f"Couldn't find an unused run name in {runs}")


class Output:
    def __init__(self, runs, scenario_path, interface_path):
        runs = Path(runs)
        runs.mkdir(parents=True, exist_ok=True)
        self.name = new_name(runs)
        self.folder = runs / self.name
        self.folder.mkdir()
        shutil.copyfile(scenario_path, self.folder / "scenario.mira")
        if interface_path:
            shutil.copyfile(interface_path, self.folder / "interface.py")
        index = runs / "runs.csv"
        new_index = not index.exists()
        with open(index, "a", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            if new_index:
                w.writerow(["started", "name", "scenario"])
            w.writerow([datetime.now().astimezone().isoformat(timespec="seconds"), self.name,
                        Path(scenario_path).name])
        self.chat = open(self.folder / "chat.jsonl", "w", encoding="utf-8")
        self.log_file = open(self.folder / "interface.log", "w", encoding="utf-8")

    def event(self, now, **fields):
        """One line of chat.jsonl."""
        record = {"time": now.isoformat(timespec="seconds"), **fields}
        self.chat.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.chat.flush()

    def log(self, text):
        self.log_file.write(text)
        self.log_file.flush()

    def close(self):
        self.chat.close()
        self.log_file.close()
