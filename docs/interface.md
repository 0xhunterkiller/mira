# Interface

The interface is a Python file that tells mira how to talk to your agent and how to change and
look at the world around it. It registers functions with decorators and ends with `mira.run()`:

```python
import mira

@mira.call_agent                       # send one message, return the reply (needed if the scenario has messages)
def talk(user, text, now):
    return my_agent.send(user, text)   # str, None (no reply) or mira.Reply(...)

@mira.action
def damage(sku, qty): ...              # @damage BRG-6205 | 5

@mira.condition
def low_stock(sku) -> bool: ...        # !if low_stock BRG-6205

@mira.template
def stock(sku) -> str: ...             # {stock:BRG-6205}

@mira.reset                            # optional hooks
def wipe(): ...
@mira.on_start
def start(run): ...
@mira.on_end
def save(run): ...
@mira.on_time
def tick(now): ...

mira.run()
```

Run it with a scenario: `python3 interface.py scenario.mira`. See [Running and runs](running.md).

## Actions, conditions and templates

| Decorator | Used by | Must return |
|---|---|---|
| `@mira.action` | <code>@name a &#124; b</code> | anything (ignored) |
| `@mira.condition` | <code>!if name a &#124; b</code> and <code>!expect name a &#124; b</code> | `True` or `False` |
| `@mira.template` | `{name}` and <code>{name:a &#124; b}</code> | `str` |

A scenario refers to each one by its function's name. To use another name, pass `name=`:

```python
@mira.action(name="restock")
def add_delivery(sku, qty): ...
```

Names use letters, digits and `_`, and can't start with a digit. Arguments always arrive as
strings; convert them yourself (`int(qty)`). mira checks every call in the scenario against the
function's signature before the run starts, so a wrong number of arguments is caught by `--check`.

A condition that returns anything other than `True` or `False` (even `1` or `None`), or a template
that returns anything other than a `str`, stops the run.

## call_agent

```python
@mira.call_agent
def talk(user, text, now):
    ...
```

Needed whenever the scenario talks to the agent: a `Name: text` line or `!you`, anywhere, in
either branch of an `!if`. Without it, mira refuses such a scenario before anything runs, naming
the first line that sends a message. A scenario with no messages, only actions, checks and time,
runs without one: a way to test a world or a simulation on its own.

mira calls it once per message, with:

- `user`: who sent it, as declared with `!user`
- `text`: the message, with templates filled in
- `now`: the scenario time the message was sent, a timezone-aware `datetime`

Return the agent's reply as a `str`, `None` if it didn't reply, or a [`mira.Reply`](#replies) to
save more than the text. Return when the agent has **finished** working on the message, not just
when it first answers: the scenario's next line runs as soon as `call_agent` returns.

## Replies

`mira.Reply` carries more than the text. Every field except `text` is optional, and all of them are
saved with the reply in `chat.jsonl` and shown by replay:

```python
mira.Reply(text,
           sent=[("Arjun", "...")],                                   # messages to other users
           thinking=["Check stock first.", "22 is below 30."],        # the agent's thoughts
           tool_calls=[mira.ToolCall("find_items", {"query": "6205"}, result="...")],
           meta={"tokens": 1834, "seconds": 7.2})                     # anything else, as JSON
```

| Field | Type |
|---|---|
| `text` | `str`, or `None` for no reply |
| `sent` | a list of `(to, text)` pairs of strings: messages the agent sent to other people |
| `thinking` | a list of `str` |
| `tool_calls` | a list of `mira.ToolCall(name, args=None, result=None)`, where `name` is a `str` and `args` and `result` can be saved as JSON |
| `meta` | a `dict` that can be saved as JSON: tokens, model, timings, anything else |

`sent`, `thinking` and `tool_calls` must be lists: a single string raises `TypeError` straight
away. A reply that doesn't fit these types stops the run.

Replay shows thinking (🧠) and tool calls (🔧) above the reply, and `meta` as `key=value` below
it.

## Hooks

| Hook | Called with | When |
|---|---|---|
| `@mira.reset` | nothing | at the start of the run, and again at the end, always. Make the agent's state empty |
| `@mira.on_start` | `run` | after the first `reset`. Bring the agent up |
| `@mira.on_time` | `now` | when the clock starts, and on every jump (`!time`, `!later`). Tell the agent's world the time |
| `@mira.on_end` | `run` | after the last step, even if the run failed, as long as `on_start` finished. Save state into `run.folder` |
| `@mira.describe_agent` | nothing | right after `on_start`. Return a `dict` describing the agent, saved in `chat.jsonl`. See below |

All hooks are optional, and each can be registered once. They work with or without brackets:
`@mira.reset` or `@mira.reset()`.

The order of a run is:

1. `reset`
2. `on_start(run)`
3. `describe_agent()`, if there is one
4. `on_time(now)`, with the start time
5. the scenario's lines, calling `call_agent`, actions, conditions, templates and `on_time`
6. `on_end(run)`, if `on_start` finished
7. `reset`

On a jump, `on_time` runs **before** mira moves its own clock: the agent's world gets to the new
time first. While it runs, `mira.now()` is still the time before the jump; the new time is its
`now`. So a world that can't skip time can really wait in `on_time`, and that wait counts toward
the jump: `!later 3m` with a 3-minute wait comes out as 3 minutes, not 6. If the world takes longer
than the jump, the clock is already past the new time when `on_time` returns, and stays there. With
[`!clock stepped`](language.md#the-clock), real time doesn't count at all: after `on_time`, the
clock is at exactly the new time, however long it took.

### Describing the agent

mira doesn't know what the agent is, so two runs of the same scenario can't be compared unless
the run says what ran. `describe_agent` returns that, as a `dict` that can be saved as JSON:
anything that could change what the agent does.

```python
@mira.describe_agent
def about():
    return {
        "model": env["MODEL_NAME"],
        "temperature": 0.7,                      # None if the provider's default
        "system_prompt": sha256(PROMPT.encode()).hexdigest()[:12],
        "max_steps": 25,
    }
```

It's saved in `chat.jsonl` as `{"time": ..., "agent": {...}}`, and shown on screen and by replay.
[`python -m mira.summary`](running.md#pass-rates-across-runs) groups runs by it, so each model gets
its own pass rates.
It runs after `on_start`, so it can ask an agent that's
already up, say for its version. Anything but a `dict` with `str` keys that can be saved as JSON
stops the run. Don't put secrets in it: it's saved as it is.

`run`, passed to `on_start` and `on_end`, has:

| Attribute | |
|---|---|
| `run.name` | the run's name, like `dog-river` |
| `run.folder` | the run's folder, a `pathlib.Path`. Save anything worth keeping here |
| `run.scenario` | the scenario file's path |
| `run.users` | the declared users |
| `run.now()` | the scenario time |

## Helpers

- **`mira.now()`** is the scenario time, from anywhere in the interface. Outside a run, it's the
  real time.
- **`mira.log(...)`** writes a line to the run's `interface.log`.
- **`print`** inside an interface function goes to the screen and to `interface.log`. When an
  interface function fails, mira adds the traceback to `interface.log` too.

Nothing else goes to `interface.log`: output from `logging` or a subprocess only shows on the
screen. To keep it, capture it and `print` it or pass it to `mira.log`.

## When something fails

If any interface function raises an exception (or calls `sys.exit()`), or returns the wrong type,
the run stops. `on_end` and `reset` still run, so the agent is cleaned up and what there was is
saved. `on_end` is skipped only if `reset` or `on_start` failed, since then there's nothing to save.

The screen lists every failure in order, so a failing `on_end` doesn't hide the first one:

```text
Stopped: @delivery (line 14) failed: KeyError('bred')
  then: @on_end failed: ...
Details in runs/dog-river/interface.log
```

The run then exits with code 1, whatever the expects said.

## Credentials

A run saves everything the agent saw, as it is. Don't give the agent real credentials through a
scenario: your world can accept made-up ones. Keys your interface or agent needs, like a model API
key, belong in `.env` or the environment, which runs never copy.

## Splitting an interface

An interface can be split over several files, but the others mustn't `import` the interface file
itself: Python would load it a second time and register everything twice. Put what they share in a
separate module. mira says so if it happens.
