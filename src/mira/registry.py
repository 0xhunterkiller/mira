"""What an interface file registers with mira: actions, conditions, templates and hooks."""
import inspect

HOOKS = ("call_agent", "reset", "on_start", "on_end", "on_time")


class Secret(str):
    """A template value the agent is sent but that runs never save: saved files show [secret]."""


class Reply:
    """What call_agent can return instead of a plain string.
    text: the reply (None for no reply). sent: messages the agent sent to others, as (to, text)."""

    def __init__(self, text=None, sent=()):
        self.text = text
        self.sent = [(str(to), str(t)) for to, t in sent]


class Registry:
    def __init__(self):
        self.actions = {}
        self.conditions = {}
        self.templates = {}
        self.hooks = {}


REGISTRY = Registry()


def _register(table, kind, fn, name):
    name = name or fn.__name__
    if name in table:
        raise TypeError(f"Two {kind}s called '{name}'.")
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
    def decorator(fn):
        if hook in REGISTRY.hooks:
            raise TypeError(f"Two @{hook} functions: {REGISTRY.hooks[hook].__name__} and {fn.__name__}.")
        REGISTRY.hooks[hook] = fn
        return fn
    decorator.__name__ = hook
    return decorator


call_agent = _hook("call_agent")  # (user, text, now) -> str, Reply or None
reset = _hook("reset")            # () -> make the agent's state empty
on_start = _hook("on_start")      # (run) -> bring the agent up
on_end = _hook("on_end")          # (run) -> save state into run.folder
on_time = _hook("on_time")        # (now) -> the scenario clock was set


def accepts(fn, count):
    """True if fn can be called with count positional arguments."""
    try:
        inspect.signature(fn).bind(*range(count))
        return True
    except TypeError:
        return False


def describe(fn):
    return f"{fn.__name__}{inspect.signature(fn)}"
