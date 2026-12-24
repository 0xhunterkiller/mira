# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""The warehouse's REST API.

GET  /healthz
GET  /items?q=bolt                  find items by name or SKU (all items without q)
GET  /items/<sku>
POST /items/<sku>/adjust            {"change": -3, "reason": "damaged"}
POST /orders                        {"customer": "Kaveri Motors", "lines": [{"sku": "BLT-M8-40", "qty": 100}]}
GET  /orders/<id>
GET  /moves?sku=...&since=...       stock moves, oldest first (both filters optional)

POSTs take an optional "at" (an ISO time) to record instead of now.
"""
import json
import os
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import db


class Handler(BaseHTTPRequestHandler):
    def send(self, status, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            raise db.Invalid("The body must be JSON.")

    def handle_errors(self, fn):
        try:
            fn()
        except db.NotFound as e:
            self.send(404, {"error": str(e)})
        except db.Invalid as e:
            self.send(400, {"error": str(e)})

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        parts = [urllib.parse.unquote(p) for p in url.path.strip("/").split("/")]
        query = dict(urllib.parse.parse_qsl(url.query))

        def go():
            if parts == ["healthz"]:
                self.send(200, {"ok": True})
            elif parts == ["items"]:
                self.send(200, {"items": db.find_items(query.get("q"))})
            elif len(parts) == 2 and parts[0] == "items":
                self.send(200, db.get_item(parts[1]))
            elif parts == ["moves"]:
                self.send(200, {"moves": db.list_moves(query.get("sku"), query.get("since"))})
            elif len(parts) == 2 and parts[0] == "orders" and parts[1].isdecimal():
                self.send(200, db.get_order(int(parts[1])))
            else:
                self.send(404, {"error": "Not found."})
        self.handle_errors(go)

    def do_POST(self):
        parts = [urllib.parse.unquote(p) for p in urllib.parse.urlsplit(self.path).path.strip("/").split("/")]

        def go():
            if len(parts) == 3 and parts[0] == "items" and parts[2] == "adjust":
                b = self.body()
                self.send(200, db.adjust(parts[1], b.get("change"), b.get("reason"), b.get("at")))
            elif parts == ["orders"]:
                b = self.body()
                self.send(201, db.place_order(b.get("customer"), b.get("lines"), b.get("at")))
            else:
                self.send(404, {"error": "Not found."})
        self.handle_errors(go)

    def log_message(self, fmt, *args):
        print(f"{self.command} {self.path} -> {args[1] if len(args) > 1 else ''}", flush=True)


if __name__ == "__main__":
    db.setup()
    port = int(os.environ.get("PORT", "8080"))
    print(f"stock listening on {port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
