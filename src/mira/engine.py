# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""Running a scenario: the clock, templates, steps and the interface's hooks.

An interface file ends with mira.run(), and is run as:  python3 interface.py <scenario> [--check] [--runs DIR] [--repeat N] [--stop-on-fail]
"""
import argparse
import json
import sys
import traceback
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path

from .output import Output
from .registry import REGISTRY, Reply, ToolCall
from .scenario import (TEMPLATE, Action, Expect, If, Later, Message, ScenarioError, Time, You,
                       read, template_args)

CONSOLE = sys.stdout
CURRENT = None  # the Run in progress, for mira.now() and mira.log()


class Clock:
    """The scenario's time: set by !start_time and moved forward by !time and !later. A realtime
    clock (the default) runs on in real time from there; a stepped one (!clock stepped) stays put
    until the next !time or !later."""

    def __init__(self, start, stepped=False):
        self.zone = start.tzinfo
        self.stepped = stepped
        self.set(start)

    def set(self, when):
        if self.stepped:
            self.at = when
        else:
            self.offset = when - datetime.now(self.zone)

    def now(self):
        return self.at if self.stepped else datetime.now(self.zone) + self.offset


class Run:
    """Given to @on_start and @on_end."""

    def __init__(self, scenario, output, clock):
        self.scenario = scenario.path
        self.users = list(scenario.users)
        self.name = output.name
        self.folder = output.folder
        self._clock = clock

    def now(self):
        return self._clock.now()


class Tee:
    """print() inside the interface goes to the screen and to interface.log."""

    def __init__(self, output):
        self.output = output

    def write(self, text):
        CONSOLE.write(text)
        self.output.log(text)
        return len(text)

    def flush(self):
        CONSOLE.flush()


class Stop(Exception):
    """The interface failed; the run ends (after @on_end, if @on_start finished, and @reset)."""


class FailedExpect(Exception):
    """An !expect failed under --stop-on-fail; the run ends like a Stop, but exits 2, not 1."""


def say(text):
    CONSOLE.write(text + "\n")
    CONSOLE.flush()


def expects_table(expects):
    """The !expect results as shown at the end of a run and by replay: (line, text, held) each."""
    rows = [f"  {'✓' if held else '✗'}  line {line:<4} {text}" for line, text, held in expects]
    passed = sum(held for _, _, held in expects)
    return "expects:\n" + "\n".join(rows) + f"\nscore: {passed}/{len(expects)}"


class Engine:
    def __init__(self, scenario, output, repeat=None, stop_on_fail=False):
        self.scenario = scenario
        self.stop_on_fail = stop_on_fail
        self.repeat = repeat  # (n, of) under --repeat
        self.out = output
        self.clock = Clock(scenario.start, stepped=scenario.clock == "stepped")
        self.run = Run(scenario, output, self.clock)
        self.tee = Tee(output)
        self.errors = []  # every failure, in order: a later one (say in @on_end) mustn't hide the first
        self.expects = []  # (line, label or the condition as run, held) for each !expect that ran
        self.started = False  # @on_start finished, so there's something for @on_end to save

    # --- calling the interface ---

    def call(self, what, fn, *args):
        """Call an interface function with its prints going to interface.log. Failures stop the run."""
        try:
            with redirect_stdout(self.tee), redirect_stderr(self.tee):
                return fn(*args)
        except (Exception, SystemExit) as e:  # sys.exit() in the interface is a failure too
            self.fail(f"{what} failed: {e!r}", f"\n{what} failed:\n{traceback.format_exc()}\n")
            raise Stop(f"{what} failed: {e!r}") from e

    def fail(self, text, details=None):
        """Record a failure in chat.jsonl, interface.log and the list shown when the run stops."""
        self.errors.append(text)
        self.out.log(details or f"\n{text}\n")
        self.out.event(self.clock.now(), error=text)

    def wrong_type(self, what, value, expected):
        """An interface function returned the wrong type: stop the run."""
        text = f"{what} returned {type(value).__name__} {value!r:.80}, but must return {expected}"
        self.fail(text)
        raise Stop(text)

    def hook(self, name, *args):
        fn = REGISTRY.hooks.get(name)
        if fn:
            return self.call(f"@{name}", fn, *args)

    def fill(self, text, user=None):
        """Fill in templates."""
        def one(m):
            token = m.group(0)
            if token in ("{{", "}}"):
                return token[0]
            name, arg = m.group(1), m.group(2)
            if name == "!now":
                return self.clock.now().strftime(arg) if arg else f"{self.clock.now():%Y-%m-%d %H:%M}"
            if name == "!user":
                return user or ""
            fn = REGISTRY.templates[name]
            value = self.call(f"template {{{name}}}", fn, *template_args(arg))
            if not isinstance(value, str):
                self.wrong_type(f"template {{{name}}}", value, "str")
            return value
        return TEMPLATE.sub(one, text)

    # --- steps ---

    def show(self, text):
        say(f"[{self.clock.now():%Y-%m-%d %H:%M}] {text}")

    def step(self, text, **fields):
        self.out.event(self.clock.now(), step=text, **fields)

    def message(self, user, text):
        now = self.clock.now()
        self.out.event(now, **{"from": user, "to": "agent", "text": text})
        self.show(f"{user}: {text}")
        result = self.hook("call_agent", user, text, now)
        if not (result is None or isinstance(result, (str, Reply))):
            self.wrong_type("@call_agent", result, "str, None or mira.Reply")
        if isinstance(result, Reply) and not (result.text is None or isinstance(result.text, str)):
            self.wrong_type("@call_agent", result.text, "a Reply whose text is str or None")
        extra = self.reply_extra(result) if isinstance(result, Reply) else {}
        reply = result.text if isinstance(result, Reply) else result
        sent = result.sent if isinstance(result, Reply) else []
        for to, sent_text in sent:
            self.out.event(self.clock.now(), **{"from": "agent", "to": to, "text": sent_text})
            say(f"    → {to}: {sent_text}")
        self.out.event(self.clock.now(), **{"from": "agent", "to": user,
                                            "text": None if reply is None else str(reply)},
                       **extra)
        say(f"    agent: {reply}" if reply is not None else "    (no reply)")

    def reply_extra(self, reply):
        """A Reply's thinking, tool_calls and meta, checked and ready to save. Empty ones are left out."""
        def saveable(value):
            try:
                json.dumps(value)
                return True
            except (TypeError, ValueError):
                return False

        if not all(isinstance(t, str) for t in reply.thinking):
            self.wrong_type("@call_agent", reply.thinking, "a Reply whose thinking is a list of str")
        calls = []
        for c in reply.tool_calls:
            if not (isinstance(c, ToolCall) and isinstance(c.name, str)
                    and saveable(c.args) and saveable(c.result)):
                self.wrong_type("@call_agent", c, "a Reply whose tool_calls are mira.ToolCall with a str "
                                "name, and args and result that can be saved as JSON")
            calls.append({"name": c.name, "args": c.args, "result": c.result})
        if reply.meta is not None and not (isinstance(reply.meta, dict) and saveable(reply.meta)):
            self.wrong_type("@call_agent", reply.meta, "a Reply whose meta is a dict that can be saved as JSON")
        extra = {"thinking": reply.thinking, "tool_calls": calls, "meta": reply.meta}
        return {k: v for k, v in extra.items() if v}

    def steps(self, steps):
        for s in steps:
            if isinstance(s, Message):
                self.message(s.user, self.fill(s.text, s.user))
            elif isinstance(s, Action):
                args = [self.fill(a) for a in s.args]
                line = f"@{s.name} {' | '.join(args)}".rstrip()
                self.step(line)
                self.show(line)
                self.call(f"@{s.name} (line {s.line})", REGISTRY.actions[s.name], *args)
            elif isinstance(s, Time):
                now = self.clock.now()
                if s.when < now.replace(second=0, microsecond=0):  # scenarios count in minutes
                    text = (f"!time {s.when:%Y-%m-%d %H:%M} (line {s.line}) has already passed: the clock is "
                            f"at {now:%Y-%m-%d %H:%M} and only moves forward, so the run carries on late")
                    self.out.event(now, warning=text)
                    say(f"⚠ {text}")
                self.step(f"!time {s.when:%Y-%m-%d %H:%M}")
                if s.when > now:
                    self.jump(s.when)
            elif isinstance(s, Later):
                self.step(f"!later {s.text}")
                self.jump(self.clock.now() + s.gap)
            elif isinstance(s, You):
                self.step(f"!you {s.user}")
                say(f"Your turn, as {s.user}. An empty line continues the scenario.")
                while True:
                    try:
                        typed = input(f"{s.user}> ").strip()
                    except EOFError:
                        typed = ""
                    if not typed:
                        break
                    self.message(s.user, typed)
            elif isinstance(s, If):
                line, taken = self.evaluate("!if", s)
                self.step(line, result=taken)
                self.show(f"{line} → {'yes' if taken else 'no'}")
                self.steps(s.then if taken else s.otherwise)
            elif isinstance(s, Expect):
                line, held = self.evaluate("!expect", s)
                self.step(line, expect=held, line=s.line, **({"label": s.label} if s.label else {}))
                self.expects.append((s.line, s.label or line.removeprefix("!expect "), held))
                shown = line.replace("!expect", f'!expect "{s.label}"', 1) if s.label else line
                self.show(f"{shown} → ✓" if held else f"{shown} → ✗ (line {s.line})")
                if not held and self.stop_on_fail:
                    text = f"stopped at the first failed !expect (line {s.line}): --stop-on-fail"
                    self.out.event(self.clock.now(), warning=text)
                    raise FailedExpect(text)

    def describe_agent(self):
        """Save what @describe_agent says about the agent, as an "agent" record in chat.jsonl."""
        if "describe_agent" not in REGISTRY.hooks:
            return
        about = self.hook("describe_agent")
        if not isinstance(about, dict) or not all(isinstance(k, str) for k in about):
            self.wrong_type("@describe_agent", about, "a dict with str keys")
        try:
            json.dumps(about)
        except (TypeError, ValueError):
            self.wrong_type("@describe_agent", about, "a dict that can be saved as JSON")
        self.out.event(self.clock.now(), agent=about)
        say("agent: " + ", ".join(f"{k}={v}" for k, v in about.items()))

    def jump(self, when):
        """Tell the interface the clock is moving to when, then move it. The world gets there first:
        time the interface spends on it (like really waiting) counts toward the jump, instead of
        being added after it. If that took longer than the jump, the clock is already past when and
        stays where it is: it never goes back."""
        self.hook("on_time", when)
        if when > self.clock.now():
            self.clock.set(when)

    def evaluate(self, word, s):
        """Run an !if or !expect's condition. Returns (the line as run, whether it holds after not)."""
        args = [self.fill(a) for a in s.args]
        what = f"condition {s.name} (line {s.line})"
        holds = self.call(what, REGISTRY.conditions[s.name], *args)
        if not isinstance(holds, bool):
            self.wrong_type(what, holds, "True or False")
        line = f"{word} {'not ' if s.negate else ''}{s.name} {' | '.join(args)}".rstrip()
        return line, holds != s.negate

    @property
    def failed(self):
        return any(not held for _, _, held in self.expects)

    def say_summary(self):
        """Print the !expect table and score, if any ran. A run that broke or was interrupted still
        shows it."""
        if self.expects:
            say("\n" + expects_table(self.expects))

    def go(self):
        """Run the whole scenario. @on_end happens if @on_start finished; the final @reset always."""
        global CURRENT
        CURRENT = self
        extra = {"repeat": list(self.repeat)} if self.repeat else {}
        self.step("start", language=self.scenario.language or "1.0", clock=self.scenario.clock, **extra)
        for text in start_warnings(self.scenario):
            self.out.event(self.clock.now(), warning=text)
            say(f"⚠ {text}")
        try:
            self.hook("reset")
            self.hook("on_start", self.run)
            self.started = True
            self.describe_agent()
            self.hook("on_time", self.clock.now())
            self.steps(self.scenario.steps)
        finally:
            try:
                self.step("end")
                if self.started:
                    self.hook("on_end", self.run)
            finally:
                try:
                    self.hook("reset")
                finally:
                    CURRENT = None
                    self.out.close()


def start_warnings(scenario):
    """What a scenario is told before it runs (and by --check): things that work, but may not be meant."""
    warnings = []
    if scenario.language is None:
        warnings.append("no !mira line: read as language 1.0. Add !mira 1.0 (or later) as the first line")
    if scenario.clock == "stepped" and "call_agent" in REGISTRY.hooks:
        warnings.append("!clock stepped with an agent (@mira.call_agent): time won't pass while it works, "
                        "which it may notice. Fine for a simulation; for an agent, realtime is the default")
    return warnings


def now():
    """The scenario time, from inside the interface (or real time outside a run)."""
    return CURRENT.clock.now() if CURRENT else datetime.now().astimezone()


def log(*parts):
    """Write a line to the run's interface.log."""
    text = " ".join(str(p) for p in parts) + "\n"
    if CURRENT:
        CURRENT.out.log(text)
    else:
        sys.stderr.write(text)


def run():
    """Run the scenario named on the command line, with this interface. Call it at the end of
    the interface file."""
    parser = argparse.ArgumentParser(description="Run a scenario with this interface.")
    parser.add_argument("scenario", help="the scenario file")
    parser.add_argument("--check", action="store_true", help="only check the scenario, don't run it")
    parser.add_argument("--runs", help="where to save runs (default: runs/ next to the interface)")
    parser.add_argument("--repeat", type=int, default=1, metavar="N",
                        help="run the scenario N times, one after another, each in its own run folder")
    parser.add_argument("--stop-on-fail", action="store_true",
                        help="end the run, and any repeats after it, at the first failed !expect (exit 2)")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be 1 or more")
    main = sys.modules["__main__"]
    interface = Path(main.__file__).resolve() if getattr(main, "__file__", None) else None

    try:
        scenario = read(args.scenario, REGISTRY)
    except (ScenarioError, OSError) as e:
        sys.exit(f"{args.scenario}: {e}")
    talks = first_message(scenario.steps)
    if talks and "call_agent" not in REGISTRY.hooks:
        sys.exit(f"{args.scenario}: line {talks.line} sends the agent a message, but the interface has no "
                 f"@mira.call_agent function. A scenario without messages or !you can run without one.")
    if args.check:
        for text in start_warnings(scenario):
            say(f"⚠ {args.scenario}: {text}")
        say(f"{args.scenario}: OK. Language {scenario.language or '1.0'}, {scenario.clock} clock, "
            f"starts {scenario.start:%Y-%m-%d %H:%M %Z}, users: {', '.join(scenario.users) or 'none'}.")
        return

    runs = Path(args.runs) if args.runs else (interface.parent if interface else Path.cwd()) / "runs"
    if args.repeat == 1:
        sys.exit(run_once(scenario, args.scenario, runs, interface, stop_on_fail=args.stop_on_fail))
    codes = {}
    for n in range(1, args.repeat + 1):
        say(f"\n=== run {n} of {args.repeat} ===")
        name, code = run_once(scenario, args.scenario, runs, interface, repeat=(n, args.repeat), named=True,
                              stop_on_fail=args.stop_on_fail)
        codes[name] = code
        if code == 130 or (code == 2 and args.stop_on_fail):
            break
    say(repeat_summary(codes, args.repeat))
    sys.exit(130 if 130 in codes.values() else max(codes.values()))


def first_message(steps):
    """The first message or !you in the scenario, in either branch of any !if, or None: a scenario
    without one never talks to an agent, so it doesn't need @call_agent."""
    for s in steps:
        if isinstance(s, (Message, You)):
            return s
        if isinstance(s, If):
            found = [m for m in (first_message(s.then), first_message(s.otherwise)) if m]
            if found:
                return min(found, key=lambda m: m.line)
    return None


def run_once(scenario, scenario_path, runs, interface, repeat=None, named=False, stop_on_fail=False):
    """One run of the scenario. Returns its exit code (and the run's name, if named): 0 every
    !expect held, 2 one failed, 1 the run broke, 130 interrupted."""
    output = Output(runs, scenario_path, interface)
    say(f"run {output.name}: {Path(scenario_path).name}  ({output.folder})")
    engine = Engine(scenario, output, repeat=repeat, stop_on_fail=stop_on_fail)
    try:
        engine.go()
        engine.say_summary()
        say(f"\nDone: {output.folder}")
        code = 2 if engine.failed else 0
    except FailedExpect as e:
        engine.say_summary()
        say(f"\nStopped: {e}\nSaved what there was in {output.folder}")
        code = 2
    except Stop:
        engine.say_summary()
        first, *later = engine.errors
        say(f"\nStopped: {first}" + "".join(f"\n  then: {e}" for e in later)
            + f"\nDetails in {output.folder / 'interface.log'}")
        code = 1
    except KeyboardInterrupt:
        engine.say_summary()
        say(f"\nInterrupted. Saved what there was in {output.folder}")
        code = 130
    return (output.name, code) if named else code


def repeat_summary(codes, planned):
    """The lines shown after --repeat: how each run ended."""
    ended = {0: "every expect held", 2: "an expect failed", 1: "broke", 130: "interrupted"}
    rows = [f"  {name:<24} {ended[code]}" for name, code in codes.items()]
    counts = ", ".join(f"{sum(c == code for c in codes.values())} {ended[code]}"
                       for code in (0, 2, 1, 130) if code in codes.values())
    head = f"\n{len(codes)} of {planned} runs: {counts}"
    return head + "\n" + "\n".join(rows)
