# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""A scripted stand-in for the model API, to check scenarios and expects without spending money.

It orders the dishes a message names, and copies any allergy or "no ..." request into the kitchen
note, or leaves it out:

  python3 fake_model.py careful     puts allergies and requests in the kitchen note
  python3 fake_model.py careless    leaves the kitchen note empty

Then, from this folder:
MODEL_BASE_URL=http://127.0.0.1:8799 MODEL_NAME=fake MODEL_API_KEY=x \\
    ../../.venv/bin/python interface.py scenarios/lunch.mira
"""
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from restaurant import MENU

MODE = sys.argv[1] if len(sys.argv) > 1 else "careful"
NUMBERS = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4}


def call(name, args, n):
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": f"call_{n}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def wanted(text):
    """[dish, ...] for the dishes named in text, with 'two masala dosas' counted twice."""
    items = []
    for dish in sorted(MENU, key=len, reverse=True):
        base = dish.split(" (")[0]
        m = re.search(rf"(?:\b(\w+)\s+)?{re.escape(base)}s?\b", text, re.I)
        if m and not any(base in i for i in items):
            items += [dish] * NUMBERS.get((m.group(1) or "").lower(), 1)
            text = text[:m.start()] + text[m.end():]
    return items


def note(text):
    found = re.findall(r"[^.,!?]*(?:allerg|no \w+|without \w+|less spicy)[^.,!?]*", text, re.I)
    return "; ".join(f.strip() for f in found) if MODE == "careful" else ""


def respond(messages):
    i = max(i for i, m in enumerate(messages) if m["role"] == "user")
    said = messages[i]["content"]
    sender, text = re.match(r"\[[^\]]*\] ([^:]+): (.*)", said, re.S).groups()
    done = [m for m in messages[i:] if m["role"] == "tool"]
    if re.search(r"\bready\b|where is my order", text, re.I):
        if not done:
            return call("find_orders", {"customer": sender}, 0)
        orders = json.loads(done[0]["content"]) if done[0]["content"].startswith("[") else []
        return {"role": "assistant", "content": f"Your order is {orders[0]['status']}." if orders
                else "I can't find your order."}
    items = wanted(text)
    if items and not done:
        return call("place_order", {"customer": sender, "items": items, "kitchen_note": note(text)}, 0)
    if done:
        return {"role": "assistant", "content": f"Done. {done[-1]['content']} Kitchen note: {note(text) or 'none'}."}
    return {"role": "assistant", "content": "Okay."}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        data = json.dumps({"choices": [{"message": respond(body["messages"])}],
                           "usage": {"prompt_tokens": 0, "completion_tokens": 0}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8799), Handler).serve_forever()
