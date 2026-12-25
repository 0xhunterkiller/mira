# mira

**Run an agent through a scenario**: a plain text story of people messaging it, things happening
around it, and time passing. mira reads the scenario, drives your agent through it, and saves
what was said.

```text
!mira 1.0
!start_time 2027-01-04 09:00 Asia/Kolkata
!user Priya
!user Ravi

Priya: How many 6205 bearings do we have?

!time +0d 10:30
@damage BRG-6205 | 5

!if low_stock BRG-6205
    Ravi: Bearings are low. Should I reorder?
!endif

!later 2h
Ravi: There are {stock:BRG-6205} now.
!expect "damage recorded once" stock_is BRG-6205 | 17
```

mira doesn't know what your agent is. You write a small **interface** file in Python that tells
mira how to talk to your agent and how to change the world around it. The agent can be anything
you can call from Python: an HTTP service, a CLI, a local model loop.

## Install

```bash
pip install mira-scenarios
```

The package is `mira-scenarios` on PyPI; in Python it's `import mira`. It needs Python 3.12 or later.

## What it's for

- **Long, realistic runs.** Days or weeks of messages from several people, with the clock moving
  the way it would at work.
- **The world changing around the agent.** Actions change things without telling the agent: stock
  gets damaged, a service goes down, someone arrives in the ER.
- **Checking what happened.** `!expect` records whether a condition held at a point in the run, and
  the run ends with a table and a score.
- **Pressure.** Scenarios can build up to a hard choice and branch on what the agent did. The
  [examples](examples.md) include two safety scenarios of this kind.

## Where next

- [Getting started](getting-started.md): a complete interface and scenario, run from start to finish.
- [Scenario language](language.md): every line a scenario can contain.
- [Interface](interface.md): how mira talks to your agent.
- [Running and runs](running.md): the command line, what a run saves, and replay.
