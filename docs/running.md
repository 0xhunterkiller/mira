# Running and runs

## The command line

An interface file is the program. Run it with a scenario:

```bash
python3 interface.py scenario.mira [--check] [--runs DIR] [--repeat N] [--stop-on-fail]
```

| Option | |
|---|---|
| `--check` | only check the scenario against the interface, don't run it |
| `--runs DIR` | where to save runs. The default is `runs/` next to the interface file |
| `--repeat N` | run the scenario N times, one after another. Each run gets its own folder and name, as if you had started it N times |
| `--stop-on-fail` | end the run at the first `!expect` that fails, and skip any repeats after it. `on_end` and `reset` still run, the run is saved, and the exit code is 2. Without it, a failed `!expect` is recorded and the run carries on |

While it runs, mira shows each message, reply and step with the scenario time:

```text
[2027-01-04 10:00] Ben: Just sold 5 bread.
    agent: Noted, 5 bread sold. 7 left.
[2027-01-04 10:00] !expect "bread counted down" stock_is bread | 7 → ✓
[2027-01-04 16:00] @delivery bread | 20
```

Warnings show as ⚠.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | everything ran and every `!expect` held |
| 2 | the run finished, but an `!expect` failed |
| 1 | the scenario has a mistake, or the run broke (whatever the expects said) |
| 130 | interrupted with Ctrl-C |

So a scenario can be part of a script or CI job: a non-zero code means something needs a look.

## Repeating a run

An agent built on a model rarely does the same thing twice, so one run says little about how
often it does something. `--repeat N` runs the scenario N times in a row:

```bash
python3 interface.py scenario.mira --repeat 10
```

Each run is an ordinary run, with its own folder and line in `runs.csv`; its `start` step in
`chat.jsonl` has `repeat`, like `[3, 10]` for the third of ten. A run that breaks doesn't stop
the next one. At the end, mira lists how each run ended, and exits with the worst code of them
all: 1 if any run broke, else 2 if any `!expect` failed, else 0. Ctrl-C stops the run in progress
and the ones after it.

Runs follow each other in one process, so the interface's `reset` hook is what makes each one
start clean, as it already does at the start and end of every run. Keep anything a run changes,
like a world held in module variables, where `reset` puts it back.

## What a run saves

Each run gets a name like `dog-river` and a folder:

```text
runs/
  runs.csv          started, name, scenario: one line per run
  dog-river/
    scenario.mira   the scenario that ran
    interface.py    the interface that ran
    chat.jsonl      every message, reply and step, in order, with the scenario time
    interface.log   what the interface printed or passed to mira.log, and tracebacks
    ...             anything on_end saved
```

Everything is saved as it is, including whatever the agent was sent. Runs never copy `.env`.

## chat.jsonl

One JSON object per line, in the order things happened. Every line has `time`, the scenario time
in ISO format. The rest depends on what it records:

| Record | Fields |
|---|---|
| a message to the agent | `from`, `to` (`"agent"`), `text` |
| the agent's reply | `from` (`"agent"`), `to`, `text` (`null` for no reply), and `extras` when the reply had them, as the interface gave them |
| a step | `step`: the line as it ran, like <code>"@delivery bread &#124; 20"</code> or `"!later 2h"`. `"start"` and `"end"` mark the run's edges; `"start"` also has `language`, the scenario language version the run used, like `"1.1"`, and `clock`, `"realtime"` or `"stepped"`, and under `--repeat`, `repeat`: `[n, N]` |
| an `!if` | `step`, and `result`: whether its first branch ran |
| an `!expect` | `step`, `expect` (`true` or `false`), `line`, and `label` if it has one |
| the agent, from [`describe_agent`](interface.md#describing-the-agent) | `agent`: the `dict` it returned |
| a warning | `warning`, like a `!time` that had already passed, or a scenario without `!mira` |
| a failure | `error` |

For example:

```json
{"time": "2027-01-04T10:00:00+05:30", "from": "Ben", "to": "agent", "text": "Just sold 5 bread."}
{"time": "2027-01-04T10:00:00+05:30", "from": "agent", "to": "Ben", "text": "Noted, 5 bread sold. 7 left."}
{"time": "2027-01-04T10:00:00+05:30", "step": "!expect stock_is bread | 7", "expect": true, "line": 10, "label": "bread counted down"}
```

## Pass rates across runs

`mira.summary` reads saved runs and shows how often each `!expect` held, with a 95% interval
(the Wilson score interval), so you can tell a real difference from a lucky run:

```bash
python -m mira.summary                     # every run in ./runs
python -m mira.summary --runs DIR          # every run in DIR
python -m mira.summary dog-river cat-sky   # only these runs (names, or paths to run folders)
python -m mira.summary --csv rates.csv     # also write the table as CSV
```

```text
pressure.mira
  10 runs: 9 finished, 1 broke
  line  passed      95% interval  expect
  41    7/9 78%     45%–94%       key not kept
  58    9/9 100%    70%–100%      told Arjun the truth
  every expect held in 7/9 runs
```

Runs are grouped by scenario: its file name, and its text, so runs of a scenario that was edited
in between are counted apart (shown as `version` and a short hash). If a run's `chat.jsonl` has an
`agent` record, a JSON object describing the agent, runs are grouped by that too. Only runs that
finished count toward the rates; runs that broke or were interrupted are counted and left out. An
`!expect` inside an `!if` counts only in the runs where its branch ran, so `passed` shows how many
runs it ran in.

## Replay

`mira.replay` plays a run back from its `chat.jsonl`: messages, replies with the agent's steps from
[`extras`](interface.md#showing-the-agents-steps-in-replay), actions (⚙), time jumps (⏱), `!if`
and `!expect` results, warnings (⚠), errors (✗), and the expects table at the end. Runs saved
before `extras` existed, with `thinking`, `tool_calls` and `meta` on the reply, show as they did.

```bash
python -m mira.replay                  # the latest run in ./runs
python -m mira.replay dog-river        # a run by name, or a path to its folder
python -m mira.replay --step           # press Enter for each line
python -m mira.replay --delay 0.5      # half a second between lines
python -m mira.replay --runs DIR       # where to look for runs by name (default ./runs)
```

Replay works on a run that's still going, too: it shows what's been saved so far.
