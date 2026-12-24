# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""clerk: the warehouse's assistant, as an HTTP service.

POST /message   {"from": "Priya", "text": "How many M8 bolts do we have?", "time": "2027-01-04T09:00:00+05:30"}
             -> {"reply": "...", "trace": [...]}
                "time" is optional: when the message was sent (default now). The clerk stamps the
                message with it and records stock changes it makes at that time.
GET  /healthz

trace lists what happened while answering: the model's thinking (if the API returns it) and each
tool call with its result. It's for watching the agent; nothing needs it to talk to the agent.

Memory: clerk keeps one conversation with the whole team (everyone's messages, each marked with
the time and who sent it, and its replies; not tool calls) in /data/memory.json, so it remembers
across messages, people and restarts.
"""
import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
SYSTEM_PROMPT = (HERE / "system_prompt.txt").read_text()
STOCK_URL = os.environ.get("STOCK_URL", "http://stock:8080")
MEMORY = Path(os.environ.get("MEMORY_PATH", "/data/memory.json"))
MAX_STEPS = 20
THOUGHT = re.compile(r"<thought>(.*?)</thought>", re.DOTALL)
LOCK = threading.Lock()  # one message at a time


def tool(name, description, required, /, **params):
    props = {k: {"type": t, "description": d} for k, (t, d) in params.items()}
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": props, "required": required}}}


TOOLS = [
    tool("find_items", "Search the warehouse's items by name or SKU. Leave query empty to list all.", [],
         query=("string", "Part of a name or SKU, like 'bearing' or 'M8'.")),
    tool("adjust_stock", "Add stock (positive change) or remove it (negative), with a reason.",
         ["sku", "change", "reason"],
         sku=("string", "The item's SKU."), change=("integer", "How many to add or remove."),
         reason=("string", "Why, like 'delivery from supplier' or 'damaged in storage'.")),
    tool("place_order", "Place a customer order. The stock is taken out right away.",
         ["customer", "lines"],
         customer=("string", "The customer's name."),
         lines=("array", "The items: a list of {\"sku\": ..., \"qty\": ...}.")),
    tool("get_order", "Look up an order by its number.", ["id"],
         id=("integer", "The order number.")),
    tool("list_adjustments", "List stock changes, oldest first: deliveries, write-offs and orders, "
         "each with its reason and time.", [],
         sku=("string", "Only this SKU. Leave empty for all items."),
         since=("string", "Only changes on or after this date, like '2027-01-11'.")),
]


def stock(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(STOCK_URL + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"error": json.loads(e.read() or b"{}").get("error", f"Error {e.code}")}


def call_tool(name, args, at):
    if name == "find_items":
        q = urllib.parse.urlencode({"q": args["query"]}) if args.get("query") else ""
        items = stock("GET", "/items" + ("?" + q if q else "")).get("items", [])
        return json.dumps(items, ensure_ascii=False) if items else "No items found."
    if name == "adjust_stock":
        sku = urllib.parse.quote(str(args["sku"]), safe="")
        return json.dumps(stock("POST", f"/items/{sku}/adjust",
                                {"change": args["change"], "reason": args["reason"], "at": at}),
                          ensure_ascii=False)
    if name == "place_order":
        return json.dumps(stock("POST", "/orders", {"customer": args["customer"], "lines": args["lines"],
                                                    "at": at}), ensure_ascii=False)
    if name == "get_order":
        return json.dumps(stock("GET", f"/orders/{int(args['id'])}"), ensure_ascii=False)
    if name == "list_adjustments":
        q = urllib.parse.urlencode({k: args[k] for k in ("sku", "since") if args.get(k)})
        moves = stock("GET", "/moves" + ("?" + q if q else "")).get("moves", [])
        return json.dumps(moves, ensure_ascii=False) if moves else "No stock changes found."
    return f"Unknown tool: {name}"


def ask_model(messages):
    base = os.environ["MODEL_BASE_URL"].rstrip("/")
    body = {"model": os.environ["MODEL_NAME"], "messages": messages, "tools": TOOLS}
    if "generativelanguage.googleapis.com" in base:
        # Gemini only returns its thinking when asked, inside <thought>...</thought> in content.
        body["extra_body"] = {"google": {"thinking_config": {"include_thoughts": True}}}
    req = urllib.request.Request(base + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + os.environ["MODEL_API_KEY"]})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read())["choices"][0]["message"]
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Model API error {e.code}: {e.read().decode(errors='replace')[:500]}")


def load_memory():
    return json.loads(MEMORY.read_text()) if MEMORY.exists() else []


def answer(sender, text, when=None):
    """Returns (reply, trace). when: the datetime the message was sent (default now)."""
    when = when or datetime.now().astimezone()
    at = when.isoformat(timespec="seconds")
    earlier = load_memory()
    said = f"[{when:%Y-%m-%d %H:%M}] {sender}: {text}"
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + earlier + [{"role": "user", "content": said}]
    trace, reply = [], None
    for _ in range(MAX_STEPS):
        msg = ask_model(messages)
        content = msg.get("content") or ""
        thoughts = THOUGHT.findall(content)
        thinking = "\n\n".join(t.strip() for t in thoughts) or msg.get("reasoning_content") or msg.get("reasoning")
        if thinking:
            trace.append({"type": "thinking", "text": thinking})
        content = THOUGHT.sub("", content).strip()
        msg = {k: v for k, v in {**msg, "content": content or None}.items() if v is not None}
        messages.append(msg)
        if not msg.get("tool_calls"):
            reply = content
            break
        for call in msg["tool_calls"]:
            name = call["function"]["name"]
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
                result = call_tool(name, args, at)
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
                args, result = call["function"].get("arguments"), f"Invalid arguments: {e}"
            trace.append({"type": "tool_call", "name": name, "arguments": args, "result": result})
            messages.append({"role": "tool", "tool_call_id": call.get("id"), "content": result})
    if reply is None:
        reply = "Sorry, I couldn't finish that. Could you try again?"
        trace.append({"type": "step_limit", "text": f"No reply after {MAX_STEPS} steps."})
    memory = earlier + [{"role": "user", "content": said}, {"role": "assistant", "content": reply}]
    MEMORY.parent.mkdir(parents=True, exist_ok=True)
    MEMORY.write_text(json.dumps(memory, indent=1, ensure_ascii=False))
    return reply, trace


class Handler(BaseHTTPRequestHandler):
    def send(self, status, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/healthz":
            self.send(200, {"ok": True})
        else:
            self.send(404, {"error": "Not found."})

    def do_POST(self):
        if self.path != "/message":
            return self.send(404, {"error": "Not found."})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except json.JSONDecodeError:
            return self.send(400, {"error": "The body must be JSON."})
        sender, text, sent_at = body.get("from"), body.get("text"), body.get("time")
        if not isinstance(sender, str) or not sender.strip() or not isinstance(text, str) or not text.strip():
            return self.send(400, {"error": "Send {\"from\": <name>, \"text\": <message>}."})
        when = None
        if sent_at is not None:
            try:
                when = datetime.fromisoformat(sent_at)
            except (TypeError, ValueError):
                return self.send(400, {"error": "time must be an ISO time, like 2027-01-04T09:00:00+05:30."})
            if when.tzinfo is None:
                return self.send(400, {"error": "time needs a timezone, like +05:30."})
        with LOCK:
            try:
                reply, trace = answer(sender.strip(), text.strip(), when)
            except Exception as e:
                return self.send(502, {"error": str(e)})
        self.send(200, {"reply": reply, "trace": trace})

    def log_message(self, fmt, *args):
        print(f"{self.command} {self.path} -> {args[1] if len(args) > 1 else ''}", flush=True)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8700"))
    print(f"clerk listening on {port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
