# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""mira: run an agent through a scenario, a plain text story of messages, actions and time.

Write an interface file:

    import mira

    @mira.call_agent
    def talk(user, text, now):          # send a message to your agent, return its reply (needed if the scenario has messages)
        ...

    @mira.action
    def add_item(sku, qty): ...         # @add_item BRG-6205 | 22        in a scenario

    @mira.condition
    def low_stock(sku): ...             # !if low_stock BRG-6205 ... !endif, or !expect low_stock BRG-6205

    @mira.template
    def stock(sku): ...                 # {stock:BRG-6205}  in a message or argument; returns a str

    @mira.reset                         # optional hooks: reset(), on_start(run), on_end(run), on_time(now)
    def wipe(): ...

    @mira.describe_agent                # optional: what agent this run is, saved in chat.jsonl
    def about(): return {"model": ..., "temperature": ...}

    mira.run()

and run it:  python3 interface.py scenario.mira

mira.LANGUAGE_VERSION is the scenario language version this mira speaks. Scenarios name theirs
on their first line, like  !mira 1.0
"""
from .engine import log, now, run
from .scenario import LANGUAGE_VERSION
from .registry import (Reply, ToolCall, action, call_agent, condition, describe_agent, on_end, on_start,
                       on_time, reset, template)

__all__ = ["run", "now", "log", "Reply", "ToolCall", "action", "condition", "template",
           "call_agent", "reset", "on_start", "on_end", "on_time", "describe_agent", "LANGUAGE_VERSION"]
