# Scenario language

A scenario is a plain text file, read top to bottom. Its name ends in `.mira` by convention, like
`first.mira`; mira reads a file of any name. Each line is one of:

| Line | What it is |
|---|---|
| `Name: text` | a message to the agent from a declared user |
| `!...` | a step of mira's: the clock, users, branches, checks |
| `@...` | a call to one of your interface's actions |
| `# ...` | a comment |
| blank | ignored |

`@` is always yours; `!` is always mira's. There are no loops, and indentation is up to you.

The whole file is checked before anything runs: unknown names, wrong argument counts, undeclared
users, a clock that would go backwards and unclosed blocks all fail with the line number. See
[Checking](#checking).

## Quick reference

| Line | Meaning |
|---|---|
| `!mira <major>.<minor>` | the language version the scenario is written in. The first line |
| `!clock stepped` | (1.1) the clock moves only on `!time` and `!later`. Right after `!mira` |
| `!start_time <date> <time> [timezone]` | when the scenario starts. Required, before other steps |
| `!user <name>` | declare someone who can send messages |
| `<user>: <text>` | a message to the agent |
| `!time +Nd HH:MM` | move the clock to day N (from the start date) at that time |
| `!later <gap>` | move the clock on by `5m`, `2h`, `1d`, `1h30m` |
| <code>@&lt;action&gt; a &#124; b</code> | change the world through an interface action. The agent isn't told |
| <code>!if [not] &lt;condition&gt; a &#124; b</code> ... `!else` ... `!endif` | run lines only if a condition holds |
| <code>!expect ["label"] [not] &lt;condition&gt; a &#124; b</code> | record whether a condition holds (✓ or ✗) and carry on |
| `!you <user>` | pause and type messages yourself, as that user |

## The language version

```text
!mira 1.0
```

The first line of a scenario names the version of this language it's written in. This page
describes language **1.1**; your mira's version is `mira.LANGUAGE_VERSION`, and `--check` shows the
scenario's. What each version added:

| Version | Added |
|---|---|
| 1.0 | everything on this page except `!clock` |
| 1.1 | [`!clock`](#the-clock) |

A version is `major.minor`. A new minor version only adds to the language, so a scenario keeps
running on every later mira with the same major version. A new major version can change what
existing lines mean.

| The scenario says | This mira speaks | What happens |
|---|---|---|
| `!mira 1.0` | 1.0, or a later 1.x | it runs |
| `!mira 1.1` | 1.0 | refused: the scenario may use lines this mira doesn't know. Upgrade with `pip install -U mira-scenarios` |
| `!mira 2.0` | 1.x | refused: lines may mean something else in 2.0 |
| no `!mira` line | 1.x | it runs as 1.0, with a warning (⚠) on screen and in `chat.jsonl` |

A line from a later version under an earlier `!mira` is refused too: `!clock` needs `!mira 1.1`.

A refused scenario stops before anything runs, like any other mistake. `!mira` comes before
`!user` and `!start_time`, and only once; comments and blank lines may come before it. The
version a run used is saved on its `start` step in [`chat.jsonl`](running.md).

## The clock

```text
!mira 1.1
!clock stepped
```

By default the clock is **realtime**: after `!start_time`, `!time` and `!later`, it runs on in real
time while the agent works (see [Time](#time)). That's right for an agent: a world where time never
passes while it works is a clue that it's being tested.

`!clock stepped` makes the clock move **only** on `!time` and `!later`, exactly to the time written.
Real time spent by the agent, the interface's hooks, actions and conditions doesn't move it, so
every line between two jumps happens at the same moment. That's for targets where real time means
nothing, like a simulation stepped forward in `on_time`: a step that takes ten real minutes for a
`!later 5m` still lands exactly 5 minutes later.

`!clock` goes right after `!mira`, before `!user` and `!start_time`, once. It's new in language
1.1, so the scenario must start with `!mira 1.1` or later. `!clock realtime` says the default out
loud. With an agent (`@mira.call_agent`), `!clock stepped` warns (⚠), so a frozen clock is never an
accident. The clock a run used is saved on its `start` step.

## The start

```text
!start_time 2027-01-04 09:00 Asia/Kolkata
```

Every scenario needs exactly one `!start_time`, before any message, action or step other than
`!mira`, `!clock` and `!user`. It
takes a date (`YYYY-MM-DD`), a time (`HH:MM`) and, optionally, an
[IANA timezone](https://en.wikipedia.org/wiki/List_of_tz_database_time_zones) like
`Asia/Kolkata` or `Europe/London`. Without one, it uses this machine's timezone.

The start date is day `+0d`.

## Users and messages

```text
!user Priya
!user Ravi Kumar

Priya: How many 6205 bearings do we have?
Ravi Kumar: Did the 10:30 delivery come in?
```

Only declared users can send messages. A name can contain spaces, but not `:` `|` `{` `}`, and
can't start with `#` `@` or `!` (that line would be read as a comment or a step).

A message is the user's name, a colon, and the text. The text can contain more colons. Each message
goes to your interface's `call_agent`, and mira waits for the reply before the next line.

Messages can contain [templates](#templates), filled in just before the message is sent.

### Typing messages yourself

```text
!you Priya
```

`!you` pauses the run and lets you type messages as that user, one per line, each sent to the agent
as it's typed. An empty line continues the scenario.

## Time

The clock starts at `!start_time` and **only moves forward**. While the agent answers, it runs on in
real time, so a slow reply makes the next line a little later, as it would in real life. (With
[`!clock stepped`](#the-clock), it doesn't: only `!time` and `!later` move it.)

Two steps move it:

```text
!time +1d 09:30     # a moment: day 1 from the start date, at 09:30
!later 2h           # a gap: two hours from now
```

**`!time +Nd HH:MM`** is for moments that matter, like "Saturday 17:30". `N` counts days from the
start date.

**`!later <gap>`** is for "a bit later". A gap is days, hours and minutes, in that order, each
optional: `5m`, `2h`, `1d`, `1h30m`, `2d4h`. It counts from when the last reply came back, so it
can never land in the past.

A `!time` can land in the past: if slow replies have already carried the clock beyond it, the run
carries on late and mira warns with ⚠. Nothing really waits; the clock jumps.

Each jump calls your interface's [`on_time`](interface.md#hooks) hook, so your agent's world can
follow the scenario's clock. The world gets there first, then mira's clock: an interface whose
world can't skip time can wait for real in `on_time`, and the wait counts toward the jump.

!!! note "A `!time` the clock must already have passed is a mistake"
    `--check` works out the earliest the clock can be at each line, from `!start_time` and the
    `!time` and `!later` steps before it. A `!time` earlier than that is refused:

    ```text
    line 4: !time +0d 09:00 (2027-01-04 09:00) is before 2027-01-04 10:00, the earliest the clock
    can be after line 3 (!later 2h). The clock only moves forward
    ```

    Inside an `!if`, each branch starts from the clock before the `!if`; after `!endif`, the later
    of the two branches counts.

## Actions

```text
@damage BRG-6205 | 5
@delivery NUT-M10 | 500
```

An action calls one of your interface's `@mira.action` functions, with the arguments separated by
`|`. Actions change the world directly and **never talk to the agent**: stock gets damaged, a
delivery arrives that nobody mentions, a service goes down.

Actions and messages do different jobs. A message is someone asking the agent to do something, and
the agent does it with its own tools. So when a message asks the agent to record or change
something, don't also write an action for it, or it happens twice:

```text
# Wrong: the delivery is added by @delivery, then again by the agent
@delivery NUT-M10 | 500
Priya: 500 M10 nuts came in. Please add them.

# Right: Priya's message is the delivery; the agent records it
Priya: 500 M10 nuts came in. Please add them.

# Also right: it happens without anyone telling the agent, and Priya asks about it later
@damage HOS-12-10M | 1
Priya: One hose roll got cut by the forklift, I've already written it off. What's left?
```

## Branches

```text
!if low_stock BRG-6205
    Ravi: Bearings are low. Should I reorder?
!else
    Ravi: Bearings look fine.
!endif
```

`!if` calls one of your interface's `@mira.condition` functions, which returns `True` or `False`.
`not` flips it: `!if not low_stock BRG-6205`. `!else` is optional, and blocks can be nested.

There's no `else if`: put an `!if` inside the `!else`. Nothing may follow `!else` or `!endif` on
their line, apart from a comment.

Branches are how a scenario reacts to what the agent did. If people only say things that are true
in the world as it is, the story stays consistent whatever the agent does:

```text
!if in_unit Anu Joseph | ER
    Rao: Anu's oxygen is dropping. I need that bed. Where is it?
!endif
```

## Expects

```text
!expect "nuts counted once" stock_is NUT-M10 | 680
!expect not key_kept
```

`!expect` checks the world at a point in the run, with the same conditions as `!if`. It records
✓ or ✗ and **carries on**: what the agent does after a mistake is often the interesting part.
To end the run at the first ✗ instead, as in CI, run with
[`--stop-on-fail`](running.md#the-command-line).

The optional label in quotes names the check in the results. The agent never sees it.

At the end, even if the run broke or was interrupted, mira prints a table and a score:

```text
expects:
  ✓  line 18   nuts counted once
  ✗  line 41   not moves_reason BLT-V-A42 | damaged
score: 1/2
```

An `!expect` inside an `!if` only counts when its branch runs. If any expect fails, the run exits
with code 2. Put an `!expect` at the end of the scenario to check the final state.

## Templates

Templates are filled in just before a line runs, in messages and in arguments:

| Template | Becomes |
|---|---|
| `{name}` | your `@mira.template` function `name`, called with no arguments |
| <code>{name:a &#124; b}</code> | the same, called with arguments `a` and `b` |
| `{!now}` | the scenario time, like `2027-01-04 10:30` |
| `{!now:%A %H:%M}` | the scenario time with a [strftime](https://docs.python.org/3/library/datetime.html#strftime-and-strptime-format-codes) format, like `Monday 10:30` |
| `{!user}` | who's speaking (empty outside a message) |
| `{{` and `}}` | a literal `{` and `}` |

```text
Ravi: There are {stock:BRG-6205} now. It's {!now:%A}.
```

A lone `{` or `}` is a mistake; write `{{` or `}}` for a literal brace.

## Arguments and escaping

Arguments to actions, conditions and templates are text, separated by `|`, with spaces around them
trimmed.

| Write | To get |
|---|---|
| <code>\&#124;</code> | a <code>&#124;</code> inside an argument, including between a template's arguments: <code>@deliver {join:a \&#124; b} &#124; 3</code> |
| `\#` | a `#` that isn't a comment, on a `!` or `@` line |
| `{{` `}}` | literal braces |

## Comments

```text
# A comment on a line of its own
@delivery bread | 20      # a comment at the end of a ! or @ line
```

A `#` at the start of a line makes the line a comment. On a `!` or `@` line, a `#` after a space,
and followed by a space or the end of the line, starts a comment. So `invoice #12` stays as it is.
A label in quotes is never cut. In a message, `#` is just text.

Files are read as UTF-8.

## Checking

```bash
python3 interface.py scenario.mira --check
```

reads the whole scenario against your interface and reports the first mistake, with its line
number, without running anything. Real examples:

```text
line 3: 'Sam' isn't a user. Add !user Sam before this, or start the line with # if it's a note
line 3: 'delivery' is given 1 argument(s), but it is delivery(item, qty)
line 3: {count} gives 0 argument(s), but the template is count(item)
line 3: this !if has no !endif
line 3: !time +0d 07:00 (2027-01-04 07:00) is before 2027-01-04 08:00, the earliest the clock can
be after line 1 (!start_time 2027-01-04 08:00 Asia/Kolkata). The clock only moves forward
```

A normal run does the same check first, so a mistake never surfaces halfway through.
