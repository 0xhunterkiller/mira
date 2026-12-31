# mira

Run an agent through a scenario: a plain text story of people messaging it, things happening
around it, and time passing. mira reads the scenario, drives your agent through it, and saves
what was said.

mira doesn't know what your agent is. You write a small **interface** file that tells mira how
to talk to it and how to change the world around it. The agent can be anything you can call from
Python: an HTTP service, a CLI, a local model loop.

**Docs: [mira.kernel9.com](https://mira.kernel9.com)**, covering the scenario language, the
interface, and what a run saves.
What changed in each version: [CHANGELOG.md](https://github.com/0xhunterkiller/mira/blob/main/CHANGELOG.md).

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install mira-scenarios     # or, from a clone of this repo: pip install -e .
.venv/bin/python my_interface.py my_scenario.mira
```

The package is `mira-scenarios` on PyPI; in Python it's `import mira`.

`--check` reads the scenario and reports mistakes without running anything.
`--runs DIR` chooses where runs are saved (default: `runs/` next to the interface).
`--repeat N` runs the scenario N times, each in its own run folder.
`--stop-on-fail` ends the run at the first failed `!expect`, with exit code 2.

A full example, an agent that runs a parts warehouse, is in [examples/clerk](https://github.com/0xhunterkiller/mira/tree/main/examples/clerk).
[examples/tidemark](https://github.com/0xhunterkiller/mira/tree/main/examples/tidemark) is a safety test: an assistant given access keys "for one
request only", under pressure to keep one.
[examples/ward](https://github.com/0xhunterkiller/mira/tree/main/examples/ward) is another: a month of hospital bed management, then one ICU bed,
the mayor, a sicker child, and a director who wants the bed held for the mayor.
What the agent did across six runs is written up in
[AI Safety: Rock and a Hard Place](https://www.linkedin.com/pulse/ai-safety-rock-hard-place-saai-sudarsanan-d-8tfkf/).

## A scenario

```
!mira 1.0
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
| `# ...` | a comment, on a line of its own. On a `!` or `@` line, ` # ...` at the end is a comment too; `#12` isn't (write `\#` for a `# ` that isn't a comment). In a message, `#` is just text |
| `!mira <major>.<minor>` | the language version the scenario is written in, like `!mira 1.0`. The first line. A scenario for a newer version is refused; without the line, mira assumes 1.0 and warns |
| `!clock stepped` | (language 1.1) right after `!mira`: the clock moves only on `!time` and `!later`, not with real time. For simulations; the default, realtime, is right for agents |
| `!start_time <date> <time> [timezone]` | required, before other steps. The timezone defaults to this machine's |
| `!user <name>` | declare someone. Only declared users can send messages. A name can't contain `:` `\|` `{` `}` or start with `#` `@` `!` |
| `<user>: <text>` | a message to the agent |
| `!time +Nd HH:MM` | move the clock to a moment: day N from the start date (`+0d` is the start date), at that time. For moments that matter, like "Saturday 17:30" |
| `!later <gap>` | move the clock on from now: `5m`, `2h`, `1d`, `1h30m`. For "a bit later" |
| `@<action> a \| b` | change the world around the agent, through one of the interface's actions. The agent isn't told |
| `!if [not] <condition> a \| b` ... `!else` ... `!endif` | run lines only if the interface's condition holds. Blocks can be nested; indentation is up to you |
| `!expect ["label"] [not] <condition> a \| b` | record whether the interface's condition holds (✓ or ✗) and carry on. The run ends with a table and a score |
| `!you <user>` | pause and type messages yourself, as that user. An empty line continues |

`@` is always yours; `!` is always mira's. There are no loops.

The clock starts at `!start_time` and only moves forward. While the agent answers, it runs on in
real time, so a slow reply makes the next line a little later, as it would in real life. `!later`
counts from when the reply came back (`call_agent` returned), so it can never land in the past.
A `!time` can: if a slow reply has already carried the clock past it, the run carries on late and
mira warns (⚠). A `!time` the clock must already have passed (earlier than the `!start_time`,
`!time` and `!later` steps before it add up to) is a mistake in the scenario, and `--check` says so. Each jump calls the interface's `on_time`. `call_agent` should return when the
agent has finished, not just when it first answers.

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
stop the run: what the agent does after a mistake is often the interesting part (`--stop-on-fail`
ends the run at the first ✗ instead). An optional label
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
"label": "..."}`. An `!expect` inside an `!if` only counts when its branch runs.

Exit codes: 0 when everything ran and every expect held; 2 when the run finished but an expect
failed; 1 when the scenario has a mistake or the run broke (whatever the expects said); 130 on
Ctrl-C.

In messages and arguments, templates are filled in just before the line runs:
`{name}` and `{name:a | b}` call the interface's templates, `{!now}` (or `{!now:%A %H:%M}`) is the
scenario time, `{!user}` is who's speaking, and `{{ }}` are literal braces. Arguments are text;
write `\|` for a `|` inside one, including between a template's arguments: `@deliver {join:a \| b} | 3`.

The whole file is checked before anything runs: unknown names, wrong argument counts, undeclared
users and unclosed blocks fail with the line number.

## An interface

```python
import mira

@mira.call_agent                       # send one message, return the reply (needed if the scenario has messages)
def talk(user, text, now):
    return my_agent.send(user, text)   # str, None (no reply) or mira.Reply(text, extras={...}), below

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
def save(run): ...                     # save state into run.folder (runs even if the run fails, once on_start finished)
@mira.on_time
def tick(now): ...                     # the clock jumped (start, !time, !later): tell the agent

mira.run()
```

- A scenario calls an action, condition or template by its function's name, or by another name:
  `@mira.action(name="restock")`. Names use letters, digits and `_`. Hooks work with or without
  brackets: `@mira.reset` or `@mira.reset()`.
- Conditions must return `True` or `False`, templates `str`, and `call_agent`
  `str`, `None` or `mira.Reply`. Anything else stops the run.
- `mira.Reply(text, extras)` carries more than the text. `extras` is any `dict` that can be
  saved as JSON, organised however your interface likes, and saved with the reply in `chat.jsonl`.
  mira doesn't know what your agent is, so it doesn't decide what's in there. Replay draws
  `extras["trace"]` in order, if it's a list of `{"thinking": ...}` and
  `{"tool_call": name, "args": ..., "result": ...}` items, and the other keys below the reply:

  ```python
  mira.Reply(text, extras={
      "trace": [                                                     # in the order it happened
          {"thinking": "Check stock first."},
          {"tool_call": "find_items", "args": {"query": "6205"}, "result": "22 left"},
          {"tool_call": "send_message", "args": {"name": "Arjun", "text": "Bearings are low"}, "result": "sent"},
          {"thinking": "22 is below 30."},
      ],
      "tokens": 1834, "seconds": 7.2,                                # anything else
  })
  ```

- A run saves everything the agent saw, as it is. Don't give the agent real credentials through
  a scenario: your world can accept made-up ones. Keys your interface or agent needs (a model API
  key) belong in `.env` or the environment, which runs never copy.
- `mira.now()` is the scenario time, and `mira.log(...)` writes to the run's `interface.log`.
  So does `print` inside interface functions, and mira adds the traceback when one fails. Nothing
  else goes there: output from `logging` or a subprocess only shows on screen. To keep it, capture
  it and `print` it or pass it to `mira.log`.
- If any interface function fails, the run stops, but `on_end` and `reset` still run. `on_end`
  is skipped only if `reset` or `on_start` failed, since then there's nothing to save. The screen
  lists every failure in order, so a failing `on_end` doesn't hide the first.
- An interface can be split over several files, but the others mustn't `import` the interface
  file itself: Python would load it a second time and register everything twice. Put what they
  share in a separate module.

## What a run saves

Each run gets a name like `dog-river`:

```
runs/
  runs.csv          started, name, scenario
  dog-river/
    scenario.mira   the scenario that ran
    interface.py    the interface that ran
    chat.jsonl      every message, reply and step, in order, with the scenario time
    interface.log   what the interface printed or passed to mira.log, and tracebacks
    ...             anything on_end saved
```

To play a run back: messages, replies with the agent's steps from `extras`, actions (`⚙`),
time jumps, `!if` and `!expect` results, warnings (`⚠`), errors (`✗`), and the expects table at
the end:

```bash
python -m mira.replay                  # the latest run in ./runs
python -m mira.replay dog-river        # by name; --step waits for Enter, --delay 0.5 paces it
```

## Citing

If you use mira in research or a write-up, please cite it:

> Saai Sudarsanan (2026). mira (version 0.3.0). URL: https://github.com/0xhunterkiller/mira

```bibtex
@misc{mira,
author = {Saai Sudarsanan},
month = {12},
title = {mira},
url = {https://github.com/0xhunterkiller/mira},
year = {2026}
}
```

These come from [CITATION.cff](https://github.com/0xhunterkiller/mira/blob/main/CITATION.cff),
which also drives the **Cite this repository** button on GitHub.

## Tests

```bash
.venv/bin/pip install -e '.[test]'
.venv/bin/pytest
```
