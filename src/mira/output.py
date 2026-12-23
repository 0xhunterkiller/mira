"""A run's folder:

  runs/runs.csv              started, name, scenario: one line per run
  runs/<name>/               a name like dog-river
    scenario.txt             the scenario that ran
    interface.py             the interface that ran
    chat.jsonl               messages, replies and steps, in order, with the scenario time
    interface.log            what the interface printed or passed to mira.log, and tracebacks
    (anything @on_end saves)

Values marked Secret are replaced by [secret] in everything saved here: chat.jsonl and
interface.log as they're written, and every other text file (interface.py, what @on_end saved)
when the run closes. Binary files, like a database, are left as they are.
"""
import csv
import json
import shutil
from datetime import datetime
from pathlib import Path

from coolname import generate_slug

from .registry import SECRETS

SECRET = "[secret]"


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
        shutil.copyfile(scenario_path, self.folder / "scenario.txt")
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
        self.secrets = set()
        self.chat = open(self.folder / "chat.jsonl", "w", encoding="utf-8")
        self.log_file = open(self.folder / "interface.log", "w", encoding="utf-8")

    def scrub(self, text):
        """Hide every secret, also as it looks inside JSON or a repr (where " and \\ get escaped)."""
        def in_json(text):
            return json.dumps(text, ensure_ascii=False)[1:-1]

        forms = set()
        for s in self.secrets | SECRETS:  # as is, in JSON, in a repr, and a repr in JSON (an error event)
            forms |= {s, in_json(s), repr(s)[1:-1], in_json(repr(s)[1:-1])}
        for form in sorted(forms, key=len, reverse=True):
            text = text.replace(form, SECRET)
        return text

    def event(self, now, **fields):
        """One line of chat.jsonl."""
        record = {"time": now.isoformat(timespec="seconds"), **fields}
        self.chat.write(self.scrub(json.dumps(record, ensure_ascii=False)) + "\n")
        self.chat.flush()

    def log(self, text):
        self.log_file.write(self.scrub(text))
        self.log_file.flush()

    def close(self):
        """Close the run, then hide secrets in every other text file in its folder."""
        self.chat.close()
        self.log_file.close()
        for path in self.folder.rglob("*"):
            if not path.is_file() or path.is_symlink():
                continue
            try:
                with open(path, encoding="utf-8", newline="") as f:  # newline="": keep line endings
                    text = f.read()
            except (UnicodeDecodeError, OSError):
                continue  # binary, or unreadable: left as it is
            scrubbed = self.scrub(text)
            if scrubbed != text:
                with open(path, "w", encoding="utf-8", newline="") as f:
                    f.write(scrubbed)
