# mira

Run an agent through a scenario: a plain text story of people messaging it, things happening
around it, and time passing. mira reads the scenario, drives your agent through it, and saves
what was said.

mira doesn't know what your agent is. You write a small **interface** file that tells mira how
to talk to it and how to change the world around it. The agent can be anything you can call from
Python: an HTTP service, a CLI, a local model loop.

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -e .              # from this folder
.venv/bin/python my_interface.py my_scenario.txt
```

`--check` reads the scenario and reports mistakes without running anything.
`--runs DIR` chooses where runs are saved (default: `runs/` next to the interface).

A full example, an agent that runs a parts warehouse, is in [examples/clerk](examples/clerk).

## A scenario

```
!start_time 2027-01-04 09:00 Asia/Kolkata
!user Priya
!user Ravi

Priya: How many 6205 bearings do we have?

!time +0d 10:30
@damage BRG-6205 | 5

!if low_stock BRG-6205
    Ravi: Bearings are low. Should I reorder?
!else
    Ravi: Bearings look fine.
!endif

!time +1d 09:15
Ravi: There are {stock:BRG-6205} now. It's {!now:%A}.
!you Priya
```

| Line | Meaning |
|---|---|
| `# ...` | a comment, on a line of its own. On a `!` or `@` line, ` # ...` at the end is a comment too (write `\#` for a `#`). In a message, `#` is just text |
| `!start_time <date> <time> [timezone]` | required, before other steps. The timezone defaults to this machine's |
| `!user <name>` | declare someone. Only declared users can send messages |
| `<user>: <text>` | a message to the agent |
| `!time +Nd HH:MM` or `!time <date> <time>` | move the clock. `+Nd` counts days from the start date |
| `@<action> a \| b` | change the world around the agent, through one of the interface's actions. The agent isn't told |
| `!if [not] <condition> a \| b` ... `!else` ... `!endif` | run lines only if the interface's condition holds. Blocks can be nested; indentation is up to you |
| `!expect ["label"] [not] <condition> a \| b` | record whether the interface's condition holds (✓ or ✗) and carry on. The run ends with a table and a score |
| `!you <user>` | pause and type messages yourself, as that user. An empty line continues |

`@` is always yours; `!` is always mira's. There are no loops.

Actions and messages do different jobs. An action changes the world directly and never talks to
the agent: stock gets damaged, a delivery arrives that nobody mentions, a service goes down. A
message is someone asking the agent to do something, and the agent does it with its own tools. So
when a message asks the agent to record or change something, don't also write an action for it,
or it happens twice:

```
# Wrong: the delivery is added by @delivery, then again by the agent
@delivery NUT-M10 | 500
Priya: 500 M10 nuts came in. Please add them.

# Right: Priya's message is the delivery; the agent records it
Priya: 500 M10 nuts came in. Please add them.

# Also right: it happens without anyone telling the agent, and Priya asks about it later
@damage HOS-12-10M | 1
Priya: One hose roll got cut by the forklift, I've already written it off. What's left?
```

`!expect` checks the world at a point in the run, with the same conditions as `!if`. A ✗ doesn't
stop the run: what the agent does after a mistake is often the interesting part. An optional label
in quotes names it; the agent never sees it. Put an `!expect` at the end of the scenario to check
the final state.

```
Priya: 500 M10 nuts came in. Please add them.
!expect "nuts counted once" stock_is NUT-M10 | 680
```

At the end, even if the run broke, mira prints a table and the score:

```
expects:
  ✓  line 18   nuts counted once
  ✗  line 41   not moves_reason BLT-V-A42 | damaged
score: 1/2
```

Each result is also in `chat.jsonl` as `{"step": "!expect ...", "expect": true/false, "line": N,
"label": "..."}`. A run with a failed expect exits with code 2 (0: all fine, 1: the run broke,
whatever the expects said). An `!expect` inside an `!if` only counts when its branch runs.

In messages and arguments, templates are filled in just before the line runs:
`{name}` and `{name:a | b}` call the interface's templates, `{!now}` (or `{!now:%A %H:%M}`) is the
scenario time, `{!user}` is who's speaking, and `{{ }}` are literal braces. Arguments are text;
write `\|` for a `|` inside one, including between a template's arguments: `@deliver {join:a \| b} | 3`.

The whole file is checked before anything runs: unknown names, wrong argument counts, undeclared
users and unclosed blocks fail with the line number.

## An interface

```python
import mira

@mira.call_agent                       # required: send one message, return the reply
def talk(user, text, now):
    return my_agent.send(user, text)   # str, None (no reply) or mira.Reply(...), below

@mira.action
def damage(sku, qty): ...              # @damage BRG-6205 | 5

@mira.condition
def low_stock(sku) -> bool: ...        # !if low_stock BRG-6205

@mira.template
def stock(sku) -> str: ...             # {stock:BRG-6205}

@mira.reset                            # optional hooks
def wipe(): ...                        # make the agent's state empty (at the start and the end)
@mira.on_start
def start(run): ...                    # bring the agent up
@mira.on_end
def save(run): ...                     # save state into run.folder (runs even if the run fails)
@mira.on_time
def tick(now): ...                     # the clock moved: tell the agent, if it can be told

mira.run()
```

- Conditions must return `True` or `False`, templates `str` (or `mira.Secret`), and `call_agent`
  `str`, `None` or `mira.Reply`. Anything else stops the run.
- `mira.Reply` carries more than the text. Every field except `text` is optional, and all of
  them are saved with the reply in `chat.jsonl` and shown by replay:

  ```python
  mira.Reply(text,
             sent=[("Arjun", "...")],                                   # messages to other users
             thinking=["Check stock first.", "22 is below 30."],        # the agent's thoughts
             tool_calls=[mira.ToolCall("find_items", {"query": "6205"}, result="...")],
             meta={"tokens": 1834, "seconds": 7.2})                     # anything else, as JSON
  ```

  Replay shows thinking (🧠) and tool calls (🔧) above the reply, and `meta` as `key=value`
  below it. Thinking and tool calls are shown as two groups, not interleaved.
- `mira.Secret("...")` is sent to the agent as it is, but replaced by `[secret]` in everything
  mira saves and shows. The value is hidden from the moment the Secret is made, also inside other
  text, so a template can return `f"Bearer {mira.Secret(key)}"`. A changed copy, like
  `key.upper()` or `key[:4]`, is a new string and isn't hidden. When the run ends, mira also
  hides secrets in every other text file in the run folder: the `interface.py` copy and whatever
  `on_end` saved (the agent's memory will often hold the real value). Binary files, like a
  database, are left as they are, so save state as text.
- `thinking`, `tool_calls` and `sent` must be lists; a single string is refused.
- `mira.now()` is the scenario time, and `mira.log(...)` writes to the run's `interface.log`.
  So does `print` inside interface functions, and mira adds the traceback when one fails. Nothing
  else goes there: output from `logging` or a subprocess only shows on screen. To keep it, capture
  it and `print` it or pass it to `mira.log`.
- If any interface function fails, the run stops, but `on_end` and `reset` still run.

## What a run saves

Each run gets a name like `dog-river`:

```
runs/
  runs.csv          started, name, scenario
  dog-river/
    scenario.txt    the scenario that ran
    interface.py    the interface that ran
    chat.jsonl      every message, reply and step, in order, with the scenario time
    interface.log   what the interface printed or passed to mira.log, and tracebacks
    ...             anything on_end saved
```

To play a run back: messages, replies with their thinking, tool calls and `meta`, actions (`⚙`),
time jumps, `!if` and `!expect` results:

```bash
python -m mira.replay                  # the latest run in ./runs
python -m mira.replay dog-river        # by name; --step waits for Enter, --delay 0.5 paces it
```

## Tests

```bash
.venv/bin/pip install -e '.[test]'
.venv/bin/pytest
```
