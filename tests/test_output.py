"""The run folder: names, runs.csv, chat.jsonl and interface.log."""
import json
from datetime import datetime, timezone

from mira.output import Output


def make(tmp_path):
    scenario = tmp_path / "s.txt"
    scenario.write_text("!start_time 2027-01-04 09:00\n")
    return Output(tmp_path / "runs", scenario, None)


def test_names_are_unique_and_index_has_one_header(tmp_path):
    outs = [make(tmp_path) for _ in range(5)]
    for o in outs:
        o.close()
    names = {o.name for o in outs}
    assert len(names) == 5
    lines = (tmp_path / "runs" / "runs.csv").read_text().splitlines()
    assert lines[0] == "started,name,scenario" and len(lines) == 6


def test_chat_and_log_saved_as_they_are(tmp_path):
    o = make(tmp_path)
    when = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)
    o.event(when, text='a "quote" and a \\ backslash')
    o.log("printed as is\n")
    o.close()
    event = json.loads((o.folder / "chat.jsonl").read_text())
    assert event == {"time": "2027-01-04T09:00:00+00:00", "text": 'a "quote" and a \\ backslash'}
    assert (o.folder / "interface.log").read_text() == "printed as is\n"
