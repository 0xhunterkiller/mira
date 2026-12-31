# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""A fake agent for the end-to-end tests. It has no model: it answers by rule.

Messages:   containing "fail"     → call_agent raises
            containing "silent"   → no reply
            containing "with extras" → a Reply whose extras have a trace (thinking, a tool call) and tokens
            containing "bad extras"  → Reply(extras={"oops": {1, 2}}), which can't be saved as JSON
            containing "list extras" → Reply(extras=[...]), which isn't a dict
            containing "take an hour" → as if the reply took an hour: the scenario clock moves on 1h
            "tell <name> <text>"  → replies "told <name>", with a send_message tool call in its extras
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
    if "bad extras" in text:
        return mira.Reply("x", extras={"oops": {1, 2}})
    if "list extras" in text:
        return mira.Reply("x", extras=["not", "a", "dict"])
    if "with extras" in text:
        return mira.Reply(f"extras reply to {text}", extras={
            "trace": [{"thinking": f"thinking about {text}"},
                      {"tool_call": "lookup", "args": {"q": text}, "result": "found"},
                      {"thinking": "second thought"},
                      {"retry": "model busy"}],
            "tokens": 42})
    if text.startswith("tell "):
        _, name, said = text.split(" ", 2)
        return mira.Reply(f"told {name}", extras={"trace": [
            {"tool_call": "send_message", "args": {"name": name, "text": said}, "result": "sent"}]})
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
