# Getting started

This page builds a complete, working mira setup: an interface for a small stand-in agent, a
scenario, a run, and a replay. The files are in
[examples/hello](https://github.com/0xhunterkiller/mira/tree/main/examples/hello).

## Install

```bash
python3 -m venv .venv
.venv/bin/pip install mira-scenarios
```

## The interface

The interface is a Python file that ends with `mira.run()`. It tells mira three things:

- **how to talk to your agent**: `@mira.call_agent` sends one message and returns the reply
- **how to change the world around it**: `@mira.action`, used by `@` lines in a scenario
- **how to look at the world**: `@mira.condition` (for `!if` and `!expect`) and `@mira.template`
  (for `{...}` in messages)

Here the agent is a stand-in, `ShopAgent`, that knows a corner shop's stock. In your own
interface, `talk` would call your real agent instead.

```python title="interface.py"
--8<-- "examples/hello/interface.py"
```

`reset` and `on_start` are optional hooks: `reset` empties the agent's state, at the start and
again at the end, and `on_start` brings it up. See [Interface](interface.md) for all of them.

## The scenario

A scenario is a plain text file. Lines starting with `!` are mira's, lines starting with `@` call
your actions, and `Name: text` is a message to the agent.

```text title="scenarios/first.mira"
--8<-- "examples/hello/scenarios/first.mira"
```

Reading it top to bottom:

1. The clock starts on Monday 4 January 2027 at 08:00, in Asia/Kolkata time. Asha and Ben are the
   people who'll message the agent.
2. Asha asks about apples.
3. Two hours later, Ben tells the agent he sold 5 bread, and `!expect` checks the agent recorded it.
4. If bread is now low, Asha says so.
5. At 16:00, 20 bread arrive. That's an action: the world changes and nobody tells the agent.
   Asha asks how many there are, and the `{count:bread}` template fills in the real count.
6. A last `!expect` checks the total.

## Check it

`--check` reads the whole scenario and reports mistakes without running anything:

```console
$ .venv/bin/python interface.py scenarios/first.mira --check
scenarios/first.mira: OK. Language 1.0, realtime clock, starts 2027-01-04 08:00 IST, users: Asha, Ben.
```

Mistakes are reported with their line number. For example, calling `@delivery` with one argument
instead of two:

```text
scenarios/first.mira: line 17: 'delivery' is given 1 argument(s), but it is delivery(item, qty)
```

## Run it

```console
$ .venv/bin/python interface.py scenarios/first.mira
run stoic-carp: first.mira  (examples/hello/runs/stoic-carp)
[2027-01-04 08:00] Asha: How many apples do we have?
    agent: We have 40 apples.
[2027-01-04 10:00] Ben: Just sold 5 bread.
    agent: Noted, 5 bread sold. 7 left.
[2027-01-04 10:00] !expect "bread counted down" stock_is bread | 7 → ✓
[2027-01-04 10:00] !if low bread → yes
[2027-01-04 10:00] Asha: Bread is low. Anything we can do?
    agent: Sorry, I didn't follow.
[2027-01-04 16:00] @delivery bread | 20
[2027-01-04 16:00] Asha: How many bread now? I count 27.
    agent: We have 27 bread.
[2027-01-04 16:00] !expect "delivery added once" stock_is bread | 27 → ✓

expects:
  ✓  line 10   bread counted down
  ✓  line 19   delivery added once
score: 2/2

Done: examples/hello/runs/stoic-carp
```

Each run gets a name, like `stoic-carp`, and a folder under `runs/` with the scenario, the
interface, every message and step in `chat.jsonl`, and the interface's log. The exit code is 0
here because every expect held; it would be 2 if one failed. See
[Running and runs](running.md).

## Replay it

```bash
.venv/bin/python -m mira.replay              # the latest run
.venv/bin/python -m mira.replay stoic-carp   # a run by name
```

Replay shows the run again from `chat.jsonl`, with the agent's thinking and tool calls if your
interface returned them. Add `--step` to go one line at a time.

## Next

- Plug in your real agent: return its reply from `call_agent`, and use
  [`mira.Reply`](interface.md#replies) with `extras` to save its thinking and tool calls too.
- Learn the rest of the [scenario language](language.md): `!you`, `!else`, labels, templates and
  escaping.
