# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""What an interface file registers with mira: actions, conditions, templates and hooks."""
import inspect
import re

HOOKS = ("call_agent", "reset", "on_start", "on_end", "on_time", "describe_agent")


class Reply:
    """What call_agent can return instead of a plain string.
    text:   the reply to the sender (None for no reply)
    extras: anything else about the turn, as a dict that can be saved as JSON, organised however
            the interface likes: the agent's thinking, its tool calls, tokens, timings...
    Both are saved with the reply in chat.jsonl. Replay shows extras["trace"] in order, if it's a
    list of {"thinking": ...} and {"tool_call": name, "args": ..., "result": ...} items, and the
    rest as JSON."""

    def __init__(self, text=None, extras=None):
        self.text = text
        self.extras = extras


class Registry:
    def __init__(self):
        self.actions = {}
        self.conditions = {}
        self.templates = {}
        self.hooks = {}


REGISTRY = Registry()


def _loaded_twice(old, new):
    """Why the same function might register twice: the interface file was run as __main__ and then
    imported again under its own name by another file."""
    if old.__qualname__ == new.__qualname__ and "__main__" in (old.__module__, new.__module__):
        return (f" The interface file was loaded twice: another file probably does 'import "
                f"{new.__module__ if new.__module__ != '__main__' else old.__module__}'. "
                f"Put what both need in a separate module.")
    return ""


def _register(table, kind, fn, name):
    if isinstance(fn, str):
        raise TypeError(f"Write @mira.{kind}(name={fn!r}), with name=.")
    name = name or fn.__name__
    if not re.fullmatch(r"[A-Za-z_]\w*", name):
        raise TypeError(f"{kind} name {name!r} can't be used in a scenario: use letters, digits and _, "
                        f"not starting with a digit.")
    if name in table:
        raise TypeError(f"Two {kind}s called '{name}'." + _loaded_twice(table[name], fn))
    table[name] = fn
    return fn


def _decorator(table, kind):
    def decorator(fn=None, *, name=None):
        if fn is None:  # used as @mira.action(name="...")
            return lambda f: _register(table, kind, f, name)
        return _register(table, kind, fn, name)
    decorator.__doc__ = f"Register a {kind}. The scenario refers to it by the function's name, or name=."
    return decorator


action = _decorator(REGISTRY.actions, "action")
condition = _decorator(REGISTRY.conditions, "condition")
template = _decorator(REGISTRY.templates, "template")


def _hook(hook):
    def decorator(fn=None):
        if fn is None:  # used as @mira.reset()
            return decorator
        if not callable(fn):
            raise TypeError(f"@mira.{hook} takes no arguments: write @mira.{hook} above the function.")
        if hook in REGISTRY.hooks:
            old = REGISTRY.hooks[hook]
            raise TypeError(f"Two @{hook} functions: {old.__name__} and {fn.__name__}."
                            + _loaded_twice(old, fn))
        REGISTRY.hooks[hook] = fn
        return fn
    decorator.__name__ = hook
    return decorator


call_agent = _hook("call_agent")  # (user, text, now) -> str, Reply or None
reset = _hook("reset")            # () -> make the agent's state empty
on_start = _hook("on_start")      # (run) -> bring the agent up
on_end = _hook("on_end")          # (run) -> save state into run.folder
on_time = _hook("on_time")        # (now) -> the clock is moving to now; mira's clock follows once it returns
describe_agent = _hook("describe_agent")  # () -> dict saved in chat.jsonl: the model, its settings, versions


def accepts(fn, count):
    """True if fn can be called with count positional arguments."""
    try:
        inspect.signature(fn).bind(*range(count))
        return True
    except TypeError:
        return False


def describe(fn):
    return f"{fn.__name__}{inspect.signature(fn)}"
