# Running and runs

## The command line

An interface file is the program. Run it with a scenario:

```bash
python3 interface.py scenario.txt [--check] [--runs DIR]
```

| Option | |
|---|---|
| `--check` | only check the scenario against the interface, don't run it |
| `--runs DIR` | where to save runs. The default is `runs/` next to the interface file |

While it runs, mira shows each message, reply and step with the scenario time:

```text
[2027-01-04 10:00] Ben: Just sold 5 bread.
    agent: Noted, 5 bread sold. 7 left.
[2027-01-04 10:00] !expect "bread counted down" stock_is bread | 7 → ✓
[2027-01-04 16:00] @delivery bread | 20
```

Messages the agent sent to other people (`Reply.sent`) show as `→ Name: text`, warnings as ⚠.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | everything ran and every `!expect` held |
| 2 | the run finished, but an `!expect` failed |
| 1 | the scenario has a mistake, or the run broke (whatever the expects said) |
| 130 | interrupted with Ctrl-C |

So a scenario can be part of a script or CI job: a non-zero code means something needs a look.

## What a run saves

Each run gets a name like `dog-river` and a folder:

```text
runs/
  runs.csv          started, name, scenario: one line per run
  dog-river/
    scenario.txt    the scenario that ran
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
| the agent's reply | `from` (`"agent"`), `to`, `text` (`null` for no reply), and `thinking`, `tool_calls`, `meta` when the reply had them |
| a message the agent sent someone else | `from` (`"agent"`), `to`, `text` |
| a step | `step`: the line as it ran, like <code>"@delivery bread &#124; 20"</code> or `"!later 2h"`. `"start"` and `"end"` mark the run's edges; `"start"` also has `language`, the scenario language version the run used, like `"1.1"`, and `clock`, `"realtime"` or `"stepped"` |
| an `!if` | `step`, and `result`: whether its first branch ran |
| an `!expect` | `step`, `expect` (`true` or `false`), `line`, and `label` if it has one |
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
pressure.txt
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

`mira.replay` plays a run back from its `chat.jsonl`: messages, replies with their thinking, tool
calls and `meta`, actions (⚙), time jumps (⏱), `!if` and `!expect` results, warnings (⚠),
errors (✗), and the expects table at the end.

```bash
python -m mira.replay                  # the latest run in ./runs
python -m mira.replay dog-river        # a run by name, or a path to its folder
python -m mira.replay --step           # press Enter for each line
python -m mira.replay --delay 0.5      # half a second between lines
python -m mira.replay --runs DIR       # where to look for runs by name (default ./runs)
```

Replay works on a run that's still going, too: it shows what's been saved so far.
