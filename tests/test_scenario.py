# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""Reading scenario files: the tree it builds, and the errors it catches before anything runs."""
from datetime import timedelta

import pytest

from mira.registry import Registry
from mira.scenario import Action, Expect, If, Later, Message, ScenarioError, Time, You, read

START = "!start_time 2027-01-04 09:00 Asia/Kolkata\n!user Priya\n!user Ravi\n"


@pytest.fixture
def registry():
    r = Registry()
    r.actions["deliver"] = lambda sku, qty: None
    r.actions["ping"] = lambda: None
    r.conditions["low"] = lambda sku: True
    r.templates["stock"] = lambda sku: 1
    r.templates["today"] = lambda: "x"
    r.templates["price"] = lambda sku, qty: 1
    return r


@pytest.fixture
def parse(tmp_path, registry):
    def go(text):
        path = tmp_path / "s.mira"
        path.write_text(text)
        return read(path, registry)
    return go


def test_tree(parse):
    s = parse(START + """
Priya: hi
@deliver A | 2
!time +1d 10:00
!if low A
    Ravi: low
    !if not low B
        Ravi: nested
    !endif
!else
    Ravi: fine
!endif
!you Ravi
""")
    assert s.users == ["Priya", "Ravi"]
    assert str(s.start) == "2027-01-04 09:00:00+05:30"
    first, action, time, block, you = s.steps
    assert first == Message(5, "Priya", "hi")
    assert action == Action(6, "deliver", ["A", "2"])
    assert isinstance(time, Time) and str(time.when) == "2027-01-05 10:00:00+05:30"
    assert isinstance(block, If) and block.name == "low" and block.args == ["A"] and not block.negate
    assert block.then[0] == Message(9, "Ravi", "low")
    inner = block.then[1]
    assert isinstance(inner, If) and inner.negate and inner.then == [Message(11, "Ravi", "nested")]
    assert block.otherwise == [Message(14, "Ravi", "fine")]
    assert you == You(16, "Ravi")


def test_expect(parse):
    s = parse(START + "!expect low A\n!if low A\n    !expect not low {stock:B}\n!endif\n")
    first, block = s.steps
    assert first == Expect(4, False, "low", ["A"])
    assert block.then == [Expect(6, True, "low", ["{stock:B}"])]
    (labelled,) = parse(START + '!expect "nuts counted once" not low A\n').steps
    assert labelled == Expect(4, True, "low", ["A"], "nuts counted once")


def test_trailing_comments_on_steps(parse):
    steps = parse(START + "@deliver A | 3  # three of them\n!if low A # check\nPriya: order #1 # stays\n"
                  "!endif   # done\n@deliver invoice #BF-2291 | 2\n@deliver x \\# y | 3\n"
                  '!expect "stock # check" low A # trailing\n').steps
    assert steps[0] == Action(4, "deliver", ["A", "3"])
    assert steps[1].args == ["A"] and steps[1].then == [Message(6, "Priya", "order #1 # stays")]
    assert steps[2] == Action(8, "deliver", ["invoice #BF-2291", "2"])  # no space after #: not a comment
    assert steps[3] == Action(9, "deliver", ["x # y", "3"])
    assert steps[4] == Expect(10, False, "low", ["A"], "stock # check")  # a label is never cut
    (escaped,) = parse(START + '!expect "a \\# b" low A\n').steps
    assert escaped.label == "a # b"


def test_time_in_branches(parse):
    # Each branch starts from the clock before the !if; after it, the later branch's clock counts.
    parse(START + "!time +1d 10:00\n!if low A\n!time +1d 12:00\n!else\n!time +1d 11:00\n!endif\n"
          "!time +1d 12:00\n")
    with pytest.raises(ScenarioError, match=r"line 10: !time \+1d 11:30 .* is before 2027-01-05 12:00, the "
                                            r"earliest the clock can be after line 6 \(!time \+1d 12:00\)"):
        parse(START + "!time +1d 10:00\n!if low A\n!time +1d 12:00\n!else\n!time +1d 11:00\n!endif\n"
              "!time +1d 11:30\n")


def test_byte_order_mark(tmp_path, registry):
    path = tmp_path / "bom.mira"
    path.write_text(START + "Priya: hi\n", encoding="utf-8-sig")
    assert read(path, registry).steps == [Message(4, "Priya", "hi")]


def test_comments_blank_lines_and_indentation(parse):
    s = parse(START + "\n   # a comment\n\n      Priya:   spaced   \n")
    assert s.steps == [Message(7, "Priya", "spaced")]


def test_message_text_can_contain_colons(parse):
    s = parse(START + "Priya: at 10:30: call me\n")
    assert s.steps[0].text == "at 10:30: call me"


def test_default_timezone_and_later(parse):
    s = parse("!start_time 2027-01-04 09:00\n!time +28d 08:15\n!later 5m\n!later 1d2h\n!later 1h30m\n")
    assert s.start.tzinfo is not None
    time, five, day, half = s.steps
    assert time.when.strftime("%Y-%m-%d %H:%M") == "2027-02-01 08:15"
    assert five == Later(3, timedelta(minutes=5), "5m")
    assert (day.gap, half.gap) == (timedelta(days=1, hours=2), timedelta(hours=1, minutes=30))


def test_templates_that_are_fine(parse):
    parse(START + "Priya: {stock:A} {today} {!now} {!now:%A} {!user} {{ }} {{json}}\n")
    parse(START + "Priya: {price:A | 2} {stock:a \\| b}\n")


def test_escaped_pipe_in_arguments(parse):
    s = parse(START + "@deliver call me \\| urgent | 2\n")
    assert s.steps[0].args == ["call me | urgent", "2"]


def test_tabs_between_words(parse):
    s = parse(START + "!later\t2h\n@deliver\tA |\t2\n!if\tnot\tlow\tA\n!endif\n!expect\t\"x\"\tlow A\n")
    later, action, block, expect = s.steps
    assert later.gap == timedelta(hours=2)
    assert action.args == ["A", "2"]
    assert block.negate and block.name == "low" and block.args == ["A"]
    assert expect.label == "x" and expect.name == "low"


@pytest.mark.parametrize("text, error", [
    ("Priya: hi\n", "line 1: 'Priya' isn't a user"),
    ("!user Priya\nPriya: hi\n", "line 2: a message before !start_time"),
    ("!user Priya\n@ping\n!start_time 2027-01-04 09:00\n", "line 2: an action before !start_time"),
    ("", "no !start_time"),
    ("!start_time tomorrow\n", "line 1: !start_time 2027-01-04 09:00"),
    ("!start_time 2027-01-04 09:00 Mars/Base\n", "line 1: unknown timezone 'Mars/Base'"),
    (START + "!start_time 2027-01-05 09:00\n", "line 4: only one !start_time"),
    (START + "!user Priya\n", "line 4: Priya is already a user"),
    (START + "!user A:B\n", "line 4: !user <name>"),
    (START + "!user #ops\n", "line 4: !user <name>, without : | { or }, and not starting with # @ or !"),
    (START + "!user @bot\n", "line 4: !user <name>"),
    (START + "!user !admin\n", "line 4: !user <name>"),
    (START + "Sam: hi\n", "line 4: 'Sam' isn't a user"),
    (START + "hello there\n", "line 4: not a step or a message"),
    (START + "Priya:\n", "line 4: the message is empty"),
    (START + "!you Sam\n", "line 4: 'Sam' isn't a user"),
    (START + "!time soon\n", "line 4: 'soon' should look like +1d 09:30"),
    (START + "!time 2027-01-06 14:00\n", "line 4: '2027-01-06 14:00' should look like +1d 09:30"),
    (START + "!time +1d 25:00\n", "line 4: '+1d 25:00' isn't a time of day"),
    (START + "!time +1d 09:00\n!time +0d 10:00\n",
     "line 5: !time +0d 10:00 (2027-01-04 10:00) is before 2027-01-05 09:00, the earliest the clock can be "
     "after line 4 (!time +1d 09:00). The clock only moves forward"),
    (START + "!later 1h30m\n!time +0d 09:30\n",
     "line 5: !time +0d 09:30 (2027-01-04 09:30) is before 2027-01-04 10:30, the earliest the clock can be "
     "after line 4 (!later 1h30m)"),
    (START + "!time +0d 08:00\n",
     "line 4: !time +0d 08:00 (2027-01-04 08:00) is before 2027-01-04 09:00, the earliest the clock can be "
     "after line 1 (!start_time 2027-01-04 09:00 Asia/Kolkata)"),
    (START + "!time +0d 10:00\n!if low A\n!later 2h\n!endif\n!time +0d 11:00\n",
     "line 8: !time +0d 11:00 (2027-01-04 11:00) is before 2027-01-04 12:00, the earliest the clock can be "
     "after line 6 (!later 2h)"),
    (START + "!time +99999999d 09:00\n", "line 4: '+99999999d 09:00' is too far from the start date"),
    (START + "!later 999999999999d\n", "line 4: '999999999999d' is too long a gap"),
    (START + "!later 99999999d\n", "line 4: !later 99999999d takes the clock past the year 9999"),
    (START + "!later soon\n", "line 4: 'soon' should look like 5m, 2h, 1d or 1h30m"),
    (START + "!later 5\n", "line 4: '5' should look like 5m"),
    (START + "!later 0m\n", "line 4: '0m' should look like 5m"),
    (START + "!later\n", "line 4: '' should look like 5m"),
    ("!user Priya\n!later 5m\n", "line 2: !later before !start_time"),
    (START + "!loop 3\n", "line 4: unknown built-in !loop"),
    (START + "@nope\n", "line 4: no @mira.action called 'nope'"),
    (START + "@deliver A\n", "line 4: 'deliver' is given 1 argument(s), but it is <lambda>(sku, qty)"),
    (START + "@ping extra\n", "line 4: 'ping' is given 1 argument(s)"),
    (START + "@ bad\n", "line 4: @<action>"),
    (START + "!if raining\n!endif\n", "line 4: no @mira.condition called 'raining'"),
    (START + "!if low\n!endif\n", "line 4: 'low' is given 0 argument(s)"),
    (START + "!if low A\nPriya: x\n", "line 4: this !if has no !endif"),
    (START + "!endif\n", "line 4: !endif without an !if"),
    (START + "!else\n", "line 4: !else without an open !if"),
    (START + "!if low A\n!else\n!else\n!endif\n", "line 6: a second !else for the !if on line 4"),
    (START + "!if low A\n!else if low B\n!endif\n", "line 5: !else takes nothing after it. For 'else if'"),
    (START + "!if low A\n!endif low A\n", "line 5: !endif takes nothing after it"),
    (START + "@deliver {price:a | b} | 3\n", "line 4: a lone '{'. Write {{ or }} for a literal brace, or \\|"),
    (START + "Priya: {nope}\n", "line 4: no @mira.template called 'nope'"),
    (START + "Priya: {stock}\n", "line 4: {stock} gives 0 argument(s)"),
    (START + "Priya: {today:x}\n", "line 4: {today:x} gives 1 argument(s)"),
    (START + "Priya: {price:A}\n", "line 4: {price:A} gives 1 argument(s)"),
    (START + "Priya: {stock:A | 2}\n", "line 4: {stock:A | 2} gives 2 argument(s)"),
    (START + "@deliver a \\| b\n", "line 4: 'deliver' is given 1 argument(s)"),
    (START + "Priya: {!today}\n", "line 4: unknown built-in template {!today}"),
    (START + "Priya: {!user:x}\n", "line 4: {!user} takes no argument"),
    (START + "Priya: a { b\n", "line 4: a lone '{'"),
    (START + "Priya: a } b\n", "line 4: a lone '}'"),
    (START + "@deliver {nope} | 1\n", "line 4: no @mira.template called 'nope'"),
    (START + "!if low {nope}\n!endif\n", "line 4: no @mira.template called 'nope'"),
    (START + "!expect raining\n", "line 4: no @mira.condition called 'raining'"),
    (START + "!expect low\n", "line 4: 'low' is given 0 argument(s)"),
    (START + "!expect\n", "line 4: !expect [not] <condition>"),
    (START + '!expect "no end low A\n', 'line 4: !expect "<label>" ... needs a label and a closing "'),
    (START + '!expect "" low A\n', 'line 4: !expect "<label>" ... needs a label'),
    (START + '!expect "label"\n', "line 4: !expect [not] <condition>"),
    (START + "!expect low {nope}\n", "line 4: no @mira.template called 'nope'"),
    ("!user Priya\n!expect low A\n", "line 2: !expect before !start_time"),
])
def test_errors(parse, text, error):
    with pytest.raises(ScenarioError) as e:
        parse(text)
    assert error in str(e.value)


def test_language(parse):
    assert parse("!mira 1.0\n" + START).language == "1.0"
    assert parse("# a note first is fine\n\n!mira 1.0 # and a comment\n" + START).language == "1.0"
    assert parse(START).language is None


def test_older_minor_runs_on_newer_mira(parse, monkeypatch):
    import mira.scenario
    monkeypatch.setattr(mira.scenario, "LANGUAGE", (1, 3))
    monkeypatch.setattr(mira.scenario, "LANGUAGE_VERSION", "1.3")
    assert parse("!mira 1.0\n" + START).language == "1.0"
    assert parse("!mira 1.3\n" + START).language == "1.3"
    with pytest.raises(ScenarioError, match=r"written for language 1\.4, but .* speaks language 1\.3"):
        parse("!mira 1.4\n" + START)


@pytest.mark.parametrize("text, error", [
    ("!mira 1.2\n" + START, r"line 1: the scenario is written for language 1\.2, but this mira .*"
                            r"speaks language 1\.1\. Upgrade it: pip install -U mira-scenarios"),
    ("!mira 2.0\n" + START, r"line 1: the scenario is written for language 2\.0.*Upgrade it"),
    ("!mira 0.9\n" + START, r"line 1: the scenario is written for language 0\.9.*reads some lines "
                            r"differently\. Update the scenario, or use an older mira-scenarios"),
    ("!mira 1\n" + START, r"line 1: !mira <major>\.<minor>, like !mira 1\.1"),
    ("!mira v1.0\n" + START, r"line 1: !mira <major>\.<minor>"),
    ("!mira 1.0.0\n" + START, r"line 1: !mira <major>\.<minor>"),
    ("!mira 01.0\n" + START, r"line 1: !mira <major>\.<minor>"),
    ("!mira 1.00\n" + START, r"line 1: !mira <major>\.<minor>"),
    ("!mira\n" + START, r"line 1: !mira <major>\.<minor>"),
    ("!mira 1.0\n!mira 1.0\n" + START, r"line 2: only one !mira"),
    (START + "!mira 1.0\n", r"line 4: !mira must be the first line, before !user and !start_time"),
    ("!user Priya\n!mira 1.0\n!start_time 2027-01-04 09:00\n", r"line 2: !mira must be the first line"),
])
def test_language_errors(parse, text, error):
    with pytest.raises(ScenarioError, match=error):
        parse(text)


def test_language_with_a_tab_or_a_byte_order_mark(tmp_path, registry):
    tab = tmp_path / "tab.mira"
    tab.write_text("!mira\t1.0\n" + START)
    assert read(tab, registry).language == "1.0"
    bom = tmp_path / "bom.mira"  # some editors put this invisible mark at the very start of a file
    bom.write_bytes(b"\xef\xbb\xbf" + ("!mira 1.0\n" + START).encode())
    assert read(bom, registry).language == "1.0"


def test_clock(parse):
    assert parse("!mira 1.1\n" + START).clock == "realtime"
    assert parse("!mira 1.1\n!clock stepped\n" + START).clock == "stepped"
    assert parse("!mira 1.1\n# a note\n\n!clock realtime  # the default, said out loud\n" + START).clock == "realtime"
    assert parse(START).clock == "realtime"


@pytest.mark.parametrize("text, error", [
    ("!mira 1.0\n!clock stepped\n" + START, r"line 2: !clock is new in language 1\.1: start the scenario with !mira 1\.1"),
    ("!clock stepped\n" + START, r"line 1: !clock is new in language 1\.1"),
    ("!mira 1.1\n" + START + "!clock stepped\n", r"line 5: !clock goes right after !mira, before !user and !start_time"),
    ("!mira 1.1\n!user Priya\n!clock stepped\n!start_time 2027-01-04 09:00\n", r"line 3: !clock goes right after !mira"),
    ("!mira 1.1\n!clock fast\n" + START, r"line 2: !clock realtime or !clock stepped"),
    ("!mira 1.1\n!clock\n" + START, r"line 2: !clock realtime or !clock stepped"),
    ("!mira 1.1\n!clock stepped\n!clock stepped\n" + START, r"line 3: only one !clock"),
])
def test_clock_errors(parse, text, error):
    with pytest.raises(ScenarioError, match=error):
        parse(text)
