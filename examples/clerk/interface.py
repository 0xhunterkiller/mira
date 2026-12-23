"""mira interface for the clerk agent (compose.yaml: the clerk and its stock service).

.venv/bin/python interface.py scenarios/first.txt

Actions:     @delivery <sku> | <qty>     stock arrives
             @damage <sku> | <qty>       stock is found damaged and written off
Conditions:  !if low_stock <sku>         at or below its reorder level
Templates:   {stock:<sku>}               how many are in stock right now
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


# --- talking to the agent ---

@mira.call_agent
def talk(user, text, now):
    req = urllib.request.Request(CLERK + "/message", method="POST",
                                 data=json.dumps({"from": user, "text": text,
                                                  "time": now.isoformat(timespec="seconds")}).encode(),
                                 headers={"Content-Type": "application/json"})
    started = time.monotonic()
    with urllib.request.urlopen(req, timeout=600) as r:
        body = json.loads(r.read())
    # The clerk's thinking and tool calls go into chat.jsonl with the reply, and show in replay.
    trace = body.get("trace", [])
    return mira.Reply(
        body["reply"],
        thinking=[t["text"] for t in trace if t["type"] == "thinking"],
        tool_calls=[mira.ToolCall(t["name"], t["arguments"], t["result"])
                    for t in trace if t["type"] == "tool_call"],
        meta={"seconds": round(time.monotonic() - started, 1)})


# --- lifecycle ---

@mira.reset
def wipe():
    """Remove the clerk's memory and the stock database: back to seed.json."""
    compose("down", "-v")


@mira.on_start
def start(run):
    compose("up", "-d", "--build")
    for _ in range(60):
        try:
            urllib.request.urlopen(CLERK + "/healthz", timeout=1)
            return
        except OSError:
            time.sleep(1)
    raise RuntimeError("The clerk didn't come up.")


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


@mira.template
def stock(sku):
    return str(item(sku)["qty"])


mira.run()
