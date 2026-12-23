"""The run folder: names, runs.csv, scrubbing secrets."""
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


def test_secrets_scrubbed_from_chat_and_log(tmp_path):
    o = make(tmp_path)
    o.secrets.add("abc123")
    o.secrets.add("abc")  # a shorter secret inside a longer one: the longer goes first
    when = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)
    o.event(when, text="key abc123 and abc")
    o.log("printed abc123\n")
    o.close()
    event = json.loads((o.folder / "chat.jsonl").read_text())
    assert event == {"time": "2027-01-04T09:00:00+00:00", "text": "key [secret] and [secret]"}
    assert (o.folder / "interface.log").read_text() == "printed [secret]\n"
