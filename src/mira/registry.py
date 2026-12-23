"""What an interface file registers with mira: actions, conditions, templates and hooks."""
import inspect

HOOKS = ("call_agent", "reset", "on_start", "on_end", "on_time")
SECRETS = set()  # every Secret's value, so it's hidden wherever it turns up, even inside other text


class Secret(str):
    """A value the agent is sent but that runs never save or show: saved files show [secret].
    The value is hidden from the moment the Secret is made, wherever it appears, so f"Bearer {key}"
    is hidden too. A changed copy (key.upper(), key[:4]) is a new string and isn't."""

    def __new__(cls, value):
        self = super().__new__(cls, value)
        for v in (str(self), str(self).strip()):
            if v.strip():  # an empty secret would hide everything
                SECRETS.add(v)
        return self


class ToolCall:
    """One tool call the agent made, for Reply(tool_calls=[...]). args and result must be
    something that can be saved as JSON."""

    def __init__(self, name, args=None, result=None):
        self.name = name
        self.args = args
        self.result = result


class Reply:
    """What call_agent can return instead of a plain string. All but text are optional.
    text:       the reply (None for no reply)
    sent:       messages the agent sent to other users, as (to, text)
    thinking:   the agent's thoughts, as a list of strings
    tool_calls: the tools it used, as a list of ToolCall
    meta:       anything else worth keeping, as a dict that can be saved as JSON (tokens, model...)
    All of it is saved with the reply in chat.jsonl and shown by replay."""

    def __init__(self, text=None, sent=(), thinking=(), tool_calls=(), meta=None):
        for name, value in (("sent", sent), ("thinking", thinking), ("tool_calls", tool_calls)):
            if isinstance(value, (str, bytes)):
                raise TypeError(f"Reply's {name} must be a list, not a single string: {name}=[...]")
        self.text = text
        self.sent = [(str(to), str(t)) for to, t in sent]
        self.thinking = list(thinking)
        self.tool_calls = list(tool_calls)
        self.meta = meta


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
