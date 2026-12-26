# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""Reading scenario files. The whole file is checked before anything runs.

  !mira 1.0                                     the language version the scenario is written in.
                                                The first line, before !user and !start_time.
                                                Without it, mira assumes 1.0 and warns
  !clock stepped                                (language 1.1) right after !mira: the clock moves
                                                only on !time and !later, not with real time.
                                                The default is !clock realtime
  # comment                                     a line of its own; on a ! or @ line, ' # ...' at
                                                the end is a comment too ('#12' isn't; write \\#
                                                for a # that is). In a message, # is just text
  !start_time 2027-01-04 09:00 [Asia/Kolkata]   required, before any message, action or !time.
                                                The timezone defaults to this machine's
  !user Priya                                   declare a user; only users can send messages
  !time +1d 09:30                               move the clock to a moment: day N from the start
                                                date, at HH:MM (the start date is +0d)
  !later 2h                                     move the clock on by a gap, from now: 5m, 2h, 1d,
                                                1h30m. The clock only moves forward, and runs on
                                                in real time while the agent answers
  !you Priya                                    you type messages as Priya; an empty line continues
  !if [not] <condition> [args | ...]            a block, run if the interface's condition says so.
  !else                                         Blocks end at !endif and can be nested; indentation
  !endif                                        is up to you
  !expect ["label"] [not] <condition> [args | ...]
                                                record whether the condition holds (✓ or ✗) and
                                                carry on. The run ends with a table of them and a
                                                score. Any ✗ makes the run exit with code 2
  @<action> [args | ...]                        call the interface's action, with these arguments.
                                                Write \\| for a | inside an argument
  Priya: <text>                                 a message from a declared user

Templates, in messages and arguments, are filled in when the line runs:
  {name} {name:a | b}       the interface's template, with arguments split like actions'
  {!now} {!now:%A %H:%M}    the scenario time (optionally with a strftime format)
  {!user}                   who is speaking
  {{ }}                     literal braces
"""
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .registry import accepts, describe

# The scenario language's version: a scenario written for MAJOR.MINOR runs on a mira that speaks
# the same MAJOR and at least that MINOR. A new MINOR only adds to the language; a new MAJOR can
# change what existing lines mean.
LANGUAGE = (1, 1)
CLOCKS = ("realtime", "stepped")
LANGUAGE_VERSION = f"{LANGUAGE[0]}.{LANGUAGE[1]}"

TEMPLATE = re.compile(r"\{\{|\}\}|\{(!?[A-Za-z_]\w*)(?::([^{}]*))?\}|[{}]")
NAME = re.compile(r"[A-Za-z_]\w*")


class ScenarioError(Exception):
    pass


@dataclass
class Message:
    line: int
    user: str
    text: str


@dataclass
class Action:
    line: int
    name: str
    args: list


@dataclass
class Time:
    line: int
    when: datetime


@dataclass
class Later:
    line: int
    gap: timedelta
    text: str  # as written, like 1h30m


@dataclass
class You:
    line: int
    user: str


@dataclass
class If:
    line: int
    negate: bool
    name: str
    args: list
    then: list = field(default_factory=list)
    otherwise: list = field(default_factory=list)


@dataclass
class Expect:
    line: int
    negate: bool
    name: str
    args: list
    label: str = ""


@dataclass
class Scenario:
    path: str
    start: datetime
    users: list
    steps: list  # Message, Action, Time, Later, You, Expect and If, with If holding its own steps
    language: str | None = None  # from !mira, as written, like "1.0"; None if the scenario has no !mira
    clock: str = "realtime"  # from !clock: "realtime" (the default) or "stepped"


def strip_comment(line):
    """A ! or @ line without its trailing ' # comment': a # after a space, and followed by a space
    or the end of the line, so '#BF-2291' stays. An !expect label in quotes is never cut. Write \\#
    for a # that isn't a comment."""
    label = re.match(r'!expect\s+"[^"]*"', line)
    keep, rest = (line[:label.end()], line[label.end():]) if label else ("", line)
    return (keep + re.split(r"\s+#(?=\s|$)", rest, maxsplit=1)[0]).replace("\\#", "#")


def package_version():
    try:
        from importlib.metadata import version
        return version("mira-scenarios")
    except Exception:
        return "unknown"


def parse_language(rest, n):
    """!mira MAJOR.MINOR: raises ScenarioError unless this mira can run it. Returns it as written."""
    m = re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)", rest)  # no leading zeros: 1.0, not 01.0 or 1.00
    if not m:
        raise ScenarioError(f"line {n}: !mira <major>.<minor>, like !mira {LANGUAGE_VERSION}")
    major, minor = int(m[1]), int(m[2])
    speaks = f"this mira (mira-scenarios {package_version()}) speaks language {LANGUAGE_VERSION}"
    if major > LANGUAGE[0] or (major == LANGUAGE[0] and minor > LANGUAGE[1]):
        raise ScenarioError(f"line {n}: the scenario is written for language {rest}, but {speaks}. "
                            f"Upgrade it: pip install -U mira-scenarios")
    if major < LANGUAGE[0]:
        raise ScenarioError(f"line {n}: the scenario is written for language {rest}, but {speaks}, "
                            f"which reads some lines differently. Update the scenario, or use an older "
                            f"mira-scenarios")
    return rest


def local_timezone():
    return datetime.now().astimezone().tzinfo


def split_args(rest):
    """'a | b | c' -> ['a', 'b', 'c']. Write \\| for a | inside an argument."""
    rest = rest.strip()
    if not rest:
        return []
    return [a.strip().replace("\\|", "|") for a in re.split(r"(?<!\\)\|", rest)]


def first_word(text):
    """'word rest' -> ('word', 'rest'), split at the first space or tab."""
    word, *rest = re.split(r"[ \t]+", text, maxsplit=1)
    return word, rest[0].strip() if rest else ""


def template_args(arg):
    """{name} -> [], {name:a} -> ['a'], {name:a | b} -> ['a', 'b']."""
    return [] if arg is None else (split_args(arg) or [""])


def check_templates(text, registry, n):
    """Raise ScenarioError for a template the interface doesn't have, or a stray brace."""
    for m in TEMPLATE.finditer(text):
        token = m.group(0)
        if token in ("{{", "}}"):
            continue
        if m.group(1) is None:
            raise ScenarioError(f"line {n}: a lone '{token}'. Write {{{{ or }}}} for a literal brace, "
                                f"or \\| for a | inside a template's arguments")
        name, arg = m.group(1), m.group(2)
        if name.startswith("!"):
            if name == "!user" and arg is not None:
                raise ScenarioError(f"line {n}: {{!user}} takes no argument")
            if name not in ("!now", "!user"):
                raise ScenarioError(f"line {n}: unknown built-in template {{{name}}}. "
                                    "There are {!now} and {!user}")
            continue
        fn = registry.templates.get(name)
        if fn is None:
            raise ScenarioError(f"line {n}: no @mira.template called '{name}'")
        count = len(template_args(arg))
        if not accepts(fn, count):
            raise ScenarioError(f"line {n}: {{{m.group(0)[1:-1]}}} gives {count} argument(s), "
                                f"but the template is {describe(fn)}")


def check_call(table, kind, name, args, n):
    fn = table.get(name)
    if fn is None:
        raise ScenarioError(f"line {n}: no @mira.{kind} called '{name}'")
    if not accepts(fn, len(args)):
        raise ScenarioError(f"line {n}: '{name}' is given {len(args)} argument(s), "
                            f"but it is {describe(fn)}")


def parse_condition(word, rest, registry, n):
    """'[not] <condition> [args | ...]', for !if and !expect. Returns (negate, name, args)."""
    name, args = first_word(rest)
    negate = name == "not"
    if negate:
        name, args = first_word(args)
    if not NAME.fullmatch(name):
        raise ScenarioError(f"line {n}: !{word} [not] <condition> [args | ...]")
    args = split_args(args)
    for a in args:  # before the count, so a | inside a template gets the right hint
        check_templates(a, registry, n)
    check_call(registry.conditions, "condition", name, args, n)
    return negate, name, args


def parse_when(text, start, n):
    """'+Nd HH:MM': day N from the start date, at that time."""
    m = re.fullmatch(r"\+(\d+)d (\d\d):(\d\d)", text)
    if not m:
        raise ScenarioError(f"line {n}: '{text}' should look like +1d 09:30: days from the start date, "
                            f"and the time")
    try:
        day = start.date() + timedelta(days=int(m[1]))
        return datetime(day.year, day.month, day.day, int(m[2]), int(m[3]), tzinfo=start.tzinfo)
    except ValueError:
        raise ScenarioError(f"line {n}: '{text}' isn't a time of day")
    except OverflowError:
        raise ScenarioError(f"line {n}: '{text}' is too far from the start date")


def parse_gap(text, n):
    """'5m', '2h', '1d', '1h30m' -> a timedelta, more than zero."""
    m = re.fullmatch(r"(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?", text)
    try:
        gap = timedelta(days=int(m[1] or 0), hours=int(m[2] or 0), minutes=int(m[3] or 0)) if m else None
    except OverflowError:
        raise ScenarioError(f"line {n}: '{text}' is too long a gap")
    if not gap:
        raise ScenarioError(f"line {n}: '{text}' should look like 5m, 2h, 1d or 1h30m")
    return gap


def parse_start(rest, n):
    parts = rest.split()
    if len(parts) not in (2, 3):
        raise ScenarioError(f"line {n}: !start_time 2027-01-04 09:00 [timezone, like Asia/Kolkata]")
    zone: tzinfo = local_timezone()
    if len(parts) == 3:
        try:
            zone = ZoneInfo(parts[2])
        except (ZoneInfoNotFoundError, ValueError):
            raise ScenarioError(f"line {n}: unknown timezone '{parts[2]}'")
    try:
        return datetime.strptime(f"{parts[0]} {parts[1]}", "%Y-%m-%d %H:%M").replace(tzinfo=zone)
    except ValueError:
        raise ScenarioError(f"line {n}: !start_time 2027-01-04 09:00 [timezone, like Asia/Kolkata]")


def read(path, registry):
    """Returns a Scenario, or raises ScenarioError naming the line."""
    start, users, language, clock, clock_line = None, [], None, "realtime", None
    top = []
    stack = []  # open !if blocks: (If, which list we're adding to)
    # The earliest the clock can be at this point, as (when, line, the step that set it): !start_time,
    # then each !time sets it and each !later adds its gap. The clock only moves forward, so a !time
    # before it is a mistake in the scenario. (A slow reply can make the real clock later still;
    # that only warns, at run time.)
    earliest = None
    times = []  # for each open !if: [earliest before it, earliest at the end of its then-branch]

    def add(step):
        (stack[-1][1] if stack else top).append(step)

    def need_start(n, what):
        if start is None:
            raise ScenarioError(f"line {n}: {what} before !start_time")

    def need_user(name, n):
        if name not in users:
            raise ScenarioError(f"line {n}: '{name}' isn't a user. Add !user {name} before this")

    with open(path, encoding="utf-8-sig") as f:  # -sig: ignore the mark some editors put first
        lines = f.read().splitlines()
    for n, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("!", "@")):
            line = strip_comment(line)
        if line.startswith("!"):
            word, rest = first_word(line[1:])
            if word == "mira":
                if language is not None:
                    raise ScenarioError(f"line {n}: only one !mira")
                if start is not None or users or top or stack:
                    raise ScenarioError(f"line {n}: !mira must be the first line, before !user and !start_time")
                language = parse_language(rest, n)
            elif word == "clock":
                if clock_line is not None:
                    raise ScenarioError(f"line {n}: only one !clock")
                if language is None or tuple(map(int, language.split("."))) < (1, 1):
                    raise ScenarioError(f"line {n}: !clock is new in language 1.1: start the scenario with !mira 1.1")
                if start is not None or users or top or stack:
                    raise ScenarioError(f"line {n}: !clock goes right after !mira, before !user and !start_time")
                if rest not in CLOCKS:
                    raise ScenarioError(f"line {n}: !clock realtime or !clock stepped")
                clock, clock_line = rest, n
            elif word == "start_time":
                if start is not None:
                    raise ScenarioError(f"line {n}: only one !start_time")
                if top or stack:
                    raise ScenarioError(f"line {n}: !start_time must come before any other step")
                start = parse_start(rest, n)
                earliest = (start, n, f"!start_time {rest}")
            elif word == "user":
                if not rest or any(c in rest for c in ":|{}") or rest[0] in "#@!":
                    raise ScenarioError(f"line {n}: !user <name>, without : | {{ or }}, and not starting "
                                        f"with # @ or ! (those lines would be read as a comment or a step)")
                if rest in users:
                    raise ScenarioError(f"line {n}: {rest} is already a user")
                users.append(rest)
            elif word == "time":
                need_start(n, "!time")
                when = parse_when(rest, start, n)
                if when < earliest[0]:
                    raise ScenarioError(f"line {n}: !time {rest} ({when:%Y-%m-%d %H:%M}) is before "
                                        f"{earliest[0]:%Y-%m-%d %H:%M}, the earliest the clock can be after "
                                        f"line {earliest[1]} ({earliest[2]}). The clock only moves forward")
                earliest = (when, n, f"!time {rest}")
                add(Time(n, when))
            elif word == "later":
                need_start(n, "!later")
                gap = parse_gap(rest, n)
                try:
                    earliest = (earliest[0] + gap, n, f"!later {rest}")
                except OverflowError:
                    raise ScenarioError(f"line {n}: !later {rest} takes the clock past the year 9999")
                add(Later(n, gap, rest))
            elif word == "you":
                need_start(n, "!you")
                need_user(rest, n)
                add(You(n, rest))
            elif word == "if":
                need_start(n, "!if")
                block = If(n, *parse_condition(word, rest, registry, n))
                add(block)
                stack.append((block, block.then))
                times.append([earliest, None])
            elif word == "expect":
                need_start(n, "!expect")
                label = ""
                if rest.startswith('"'):
                    label, quote, rest = rest[1:].partition('"')
                    label, rest = label.strip(), rest.strip()
                    if not quote or not label:
                        raise ScenarioError(f'line {n}: !expect "<label>" ... needs a label and a closing "')
                add(Expect(n, *parse_condition(word, rest, registry, n), label))
            elif word in ("else", "endif") and rest:
                raise ScenarioError(f"line {n}: !{word} takes nothing after it"
                                    + (". For 'else if', put an !if inside the !else" if word == "else" else ""))
            elif word == "else":
                if not stack:
                    raise ScenarioError(f"line {n}: !else without an open !if")
                if stack[-1][1] is stack[-1][0].otherwise:
                    raise ScenarioError(f"line {n}: a second !else for the !if on line {stack[-1][0].line}")
                stack[-1] = (stack[-1][0], stack[-1][0].otherwise)
                times[-1][1], earliest = earliest, times[-1][0]  # the else branch starts where the !if did
            elif word == "endif":
                if not stack:
                    raise ScenarioError(f"line {n}: !endif without an !if")
                stack.pop()
                _, then_end = times.pop()
                # after the block, the later of the two branches' clocks (the then-branch may be the only one)
                earliest = max((t for t in (earliest, then_end) if t), key=lambda t: t[0])
            else:
                raise ScenarioError(f"line {n}: unknown built-in !{word}")
        elif line.startswith("@"):
            need_start(n, "an action")
            name, args = first_word(line[1:])
            if not NAME.fullmatch(name):
                raise ScenarioError(f"line {n}: @<action> [args | ...]")
            args = split_args(args)
            for a in args:  # before the count, so a | inside a template gets the right hint
                check_templates(a, registry, n)
            check_call(registry.actions, "action", name, args, n)
            add(Action(n, name, args))
        else:
            name, colon, text = line.partition(":")
            if colon and name.strip() not in users:
                raise ScenarioError(f"line {n}: '{name.strip()}' isn't a user. Add !user {name.strip()} "
                                    f"before this, or start the line with # if it's a note")
            if not colon:
                raise ScenarioError(f"line {n}: not a step or a message. A message starts with a "
                                    f"declared user, like 'Priya: ...'")
            need_start(n, "a message")
            text = text.strip()
            if not text:
                raise ScenarioError(f"line {n}: the message is empty")
            check_templates(text, registry, n)
            add(Message(n, name.strip(), text))
    if stack:
        raise ScenarioError(f"line {stack[-1][0].line}: this !if has no !endif")
    if start is None:
        raise ScenarioError("no !start_time. Every scenario needs one, like !start_time 2027-01-04 09:00")
    return Scenario(str(path), start, users, top, language, clock)
