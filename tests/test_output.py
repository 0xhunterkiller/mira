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


def test_secret_with_quote_and_backslash(tmp_path):
    # JSON writes " as \" and \ as \\, and a repr doubles the \: all of them must be hidden.
    o = make(tmp_path)
    key = 'pa"ss\\word'
    o.secrets.add(key)
    when = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)
    o.event(when, text=f"the key is {key}", error=repr(RuntimeError(key)))
    o.log(f"failed: {RuntimeError(key)!r}\n")
    o.close()
    saved = (o.folder / "chat.jsonl").read_text() + (o.folder / "interface.log").read_text()
    assert "word" not in saved
    assert json.loads((o.folder / "chat.jsonl").read_text())["text"] == "the key is [secret]"


def test_other_text_files_scrubbed_at_close(tmp_path):
    o = make(tmp_path)
    o.secrets.add("abc123")
    (o.folder / "memory.json").write_text('{"said": "abc123"}\r\n', newline="")
    (o.folder / "sub").mkdir()
    (o.folder / "sub" / "notes.txt").write_text("abc123")
    (o.folder / "db.bin").write_bytes(b"\xff\xfeabc123")  # not text: left alone
    o.close()
    assert (o.folder / "memory.json").read_bytes() == b'{"said": "[secret]"}\r\n'
    assert (o.folder / "sub" / "notes.txt").read_text() == "[secret]"
    assert (o.folder / "db.bin").read_bytes() == b"\xff\xfeabc123"
