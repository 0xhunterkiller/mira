# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""A fake agent for the end-to-end tests. It has no model: it answers by rule.

Messages:   containing "fail"     → call_agent raises
            containing "silent"   → no reply
            containing "with meta" → a Reply with thinking, tool_calls and meta
            containing "bad meta", "bad thinking", "bad tool" → a Reply with that field wrong
            containing "string thinking" → Reply(thinking="one string"), which mira refuses
            containing "take an hour" → as if the reply took an hour: the scenario clock moves on 1h
            "tell <name> <text>"  → sends <text> to <name>, replies "told <name>"
            anything else         → replies "echo: <text> @ <HH:MM>"
Actions:    @set <flag> | <value>      @boom (raises)
Conditions: !if flag <flag> | <value>  true if the flag has that value
Templates:  {flag:<name>}  {join:<a> | <b>}  {nothing}
Hooks:      all of them; each writes a line to interface.log
"""
import mira

flags = {}


@mira.call_agent
def talk(user, text, now):
    print(f"agent got from {user}: {text}")
    if "take an hour" in text:  # a slow reply, without waiting an hour: reach into mira's clock
        from datetime import timedelta
        clock = mira.engine.CURRENT.clock
        clock.set(clock.now() + timedelta(hours=1))
    if "fail" in text:
        raise RuntimeError("the agent fell over")
    if "silent" in text:
        return None
    if "bad meta" in text:
        return mira.Reply("x", meta={"oops": {1, 2}})
    if "bad thinking" in text:
        return mira.Reply("x", thinking=[42])
    if "string thinking" in text:
        return mira.Reply("x", thinking="one string")
    if "bad tool" in text:
        return mira.Reply("x", tool_calls=[{"name": "lookup"}])
    if "with meta" in text:
        return mira.Reply(f"meta reply to {text}",
                          thinking=[f"thinking about {text}", "second thought"],
                          tool_calls=[mira.ToolCall("lookup", {"q": text}, "found")],
                          meta={"tokens": 42})
    if text.startswith("tell "):
        _, name, said = text.split(" ", 2)
        return mira.Reply(f"told {name}", sent=[(name, said)])
    return f"echo: {text} @ {now:%H:%M}"


@mira.action
def set(flag, value):
    flags[flag] = value


@mira.action
def boom():
    raise ValueError("boom")


@mira.condition
def flag(name, value):
    return flags.get(name) == value


@mira.template(name="flag")
def flag_value(name):
    return flags.get(name, "")


@mira.template
def join(a, b):
    return f"{a}+{b}"


@mira.template
def nothing():
    return "nothing"


@mira.reset
def wipe():
    mira.log("hook reset")
    flags.clear()


@mira.on_start
def start(run):
    mira.log(f"hook on_start {run.name} users={','.join(run.users)}")


@mira.on_end
def end(run):
    mira.log("hook on_end")
    (run.folder / "saved.txt").write_text(f"flags={sorted(flags.items())} now={mira.now():%Y-%m-%d %H:%M}")


@mira.on_time
def tick(now):
    mira.log(f"hook on_time {now:%Y-%m-%d %H:%M}")


mira.run()
