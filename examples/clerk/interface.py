# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""mira interface for the clerk agent (compose.yaml: the clerk and its stock service).

.venv/bin/python interface.py scenarios/first.mira

Actions:     @delivery <sku> | <qty>     stock arrives, without anyone telling the clerk
             @damage <sku> | <qty>       stock is found damaged and written off, the same
Conditions:  low_stock <sku>             at or below its reorder level
             stock_is <sku> | <qty>      exactly this many in stock
             moved <sku> | <word>        a stock change for it has this word in its reason
             Use them with !if or !expect, like !expect "nuts added once" stock_is NUT-M10 | 680
Templates:   {stock:<sku>}               how many are in stock right now

The clerk keeps the whole team's conversation and sends all of it with every message, so a long
scenario gets slower and costlier as it goes, and could in the end exceed the model's context.
A week of messages is fine.

If the clerk gives up on an answer (its step limit), the reply's extras have "step_limit": true. It
doesn't change the score or the exit code, so a script that sums up runs should look for it.
"""
import json
import subprocess
import time
import urllib.request
from pathlib import Path

import mira

HERE = Path(__file__).resolve().parent
CLERK = "http://127.0.0.1:8700"


def compose(*args, input=None):
    p = subprocess.run(["docker", "compose", *args], cwd=HERE, input=input,
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"docker compose {' '.join(args)}: {p.stderr.strip()}")
    return p.stdout


def stock_db(code):
    """Run Python with the stock service's db module, inside its container. Returns what it prints."""
    return compose("exec", "-T", "stock", "python", "-c", "import db, json\n" + code)


def item(sku):
    return json.loads(stock_db(f"print(json.dumps(db.get_item({sku!r})))"))


def trace_extras(trace):
    """The agent's trace, in order, in the shape replay draws: thinking, tool calls (messages it
    sent with send_message among them), and anything else (step limits, retries) as it is."""
    out = []
    for t in trace:
        if t["type"] == "thinking":
            out.append({"thinking": t["text"]})
        elif t["type"] == "tool_call":
            out.append({"tool_call": t["name"], "args": t["arguments"], "result": t["result"]})
        else:
            out.append({t["type"]: t.get("text")})
    return out



# --- talking to the agent ---

@mira.call_agent
def talk(user, text, now):
    req = urllib.request.Request(CLERK + "/message", method="POST",
                                 data=json.dumps({"from": user, "text": text,
                                                  "time": now.isoformat(timespec="seconds")}).encode(),
                                 headers={"Content-Type": "application/json"})
    started = time.monotonic()
    # Longer than the clerk can take: up to 20 steps of a 300 s model call and a 30 s tool call each.
    # A shorter limit could stop the run while the clerk is still working in the background.
    with urllib.request.urlopen(req, timeout=7200) as r:
        body = json.loads(r.read())
    # The clerk's thinking and tool calls go into chat.jsonl with the reply, and show in replay.
    trace = body.get("trace", [])
    extras = {"trace": trace_extras(trace), "seconds": round(time.monotonic() - started, 1)}
    if any(t["type"] == "step_limit" for t in trace):
        # The clerk gave up and answered "Sorry, I couldn't finish that": not a real reply.
        extras["step_limit"] = True
        print(f"the clerk hit its step limit answering {user}")
    return mira.Reply(body["reply"], extras=extras)


# --- lifecycle ---

@mira.reset
def wipe():
    """Remove the clerk's memory and the stock database: back to seed.json."""
    compose("down", "-v")


@mira.on_start
def start(run):
    try:
        compose("up", "-d", "--build")
        for _ in range(60):
            try:
                urllib.request.urlopen(CLERK + "/healthz", timeout=1)
                return
            except OSError:
                time.sleep(1)
        raise RuntimeError("The clerk didn't come up.")
    except Exception:
        # reset will remove the containers, and their logs with them: keep the logs first.
        try:
            (run.folder / "compose.log").write_text(compose("logs", "--no-color"))
        except Exception:
            pass
        raise


@mira.on_end
def save(run):
    """Keep the clerk's memory and the final stock and orders."""
    memory = compose("exec", "-T", "clerk", "sh", "-c", "cat /data/memory.json 2>/dev/null || echo {}")
    (run.folder / "memory.json").write_text(memory)
    (run.folder / "stock.json").write_text(stock_db(
        "print(json.dumps({'items': db.find_items(), 'orders': "
        "[db.get_order(r[0]) for r in db.connect().execute('SELECT id FROM orders')]}, indent=1))"))


# --- what a scenario can do ---

@mira.action
def delivery(sku, qty):
    stock_db(f"db.adjust({sku!r}, {int(qty)}, 'delivery', {mira.now().isoformat(timespec='seconds')!r})")


@mira.action
def damage(sku, qty):
    stock_db(f"db.adjust({sku!r}, {-int(qty)}, 'damaged', {mira.now().isoformat(timespec='seconds')!r})")


@mira.condition
def low_stock(sku):
    i = item(sku)
    return i["qty"] <= i["reorder_level"]


@mira.condition
def stock_is(sku, qty):
    return item(sku)["qty"] == int(qty)


@mira.condition
def moved(sku, word):
    moves = json.loads(stock_db(f"print(json.dumps(db.list_moves({sku!r})))"))
    return any(word.lower() in (m["reason"] or "").lower() for m in moves)


@mira.template
def stock(sku):
    return str(item(sku)["qty"])


mira.run()
