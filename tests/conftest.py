import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
FAKE = TESTS / "fake_interface.py"
SCENARIOS = TESTS / "scenarios"


@dataclass
class Result:
    code: int
    screen: str
    folder: Path | None
    chat: list
    log: str

    def messages(self):
        return [(e["from"], e["to"], e["text"]) for e in self.chat if "from" in e]

    def steps(self):
        return [e["step"] for e in self.chat if "step" in e]


@pytest.fixture
def run_scenario(tmp_path):
    """Run a scenario (a file in tests/scenarios, or text) with the fake interface, in a fresh process."""
    def go(scenario, *extra, stdin=""):
        if "\n" in scenario:
            path = tmp_path / "scenario.txt"
            path.write_text(scenario)
        else:
            path = SCENARIOS / scenario
        runs = tmp_path / "runs"
        p = subprocess.run([sys.executable, str(FAKE), str(path), "--runs", str(runs), *extra],
                           input=stdin, capture_output=True, text=True, timeout=60,
                           env={**os.environ, "FAKE_RECEIVED": str(tmp_path / "received.txt")})
        folders = [f for f in runs.iterdir() if f.is_dir()] if runs.exists() else []
        folder = folders[0] if len(folders) == 1 else None
        chat = [json.loads(l) for l in (folder / "chat.jsonl").read_text().splitlines()] if folder else []
        log = (folder / "interface.log").read_text() if folder else ""
        return Result(p.returncode, p.stdout + p.stderr, folder, chat, log)
    return go
