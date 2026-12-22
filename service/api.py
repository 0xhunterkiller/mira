import json
import os
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import db

PORT = int(os.environ.get("PORT", "8080"))


class Handler(BaseHTTPRequestHandler):
    def send(self, status, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        data = json.loads(self.rfile.read(n) or b"{}")
        if not isinstance(data, dict):
            raise db.Invalid("Body must be a JSON object.")
        return data

    def handle_request(self, method):
        url = urlparse(self.path)
        path = url.path.rstrip("/")
        try:
            if method == "GET" and path == "/healthz":
                return self.send(200, {"ok": True})

            if method == "GET" and path == "/v1/bookings":
                q = {k: v[0] for k, v in parse_qs(url.query).items()}
                if not q.get("business"):
                    raise db.Invalid("business is required.")
                rows = db.find_bookings(q["business"], q.get("date"), q.get("name"))
                return self.send(200, {"bookings": rows})

            if method == "POST" and path == "/v1/bookings":
                b = self.body()
                if not b.get("business") or not isinstance(b.get("details"), dict):
                    raise db.Invalid("business and details are required.")
                return self.send(201, db.add_booking(b["business"], b["details"]))

            m = re.fullmatch(r"/v1/bookings/(\d+)", path)
            if method == "PATCH" and m:
                return self.send(200, db.change_booking(int(m[1]), self.body()))

            m = re.fullmatch(r"/v1/bookings/(\d+)/cancel", path)
            if method == "POST" and m:
                return self.send(200, db.cancel_booking(int(m[1])))

            m = re.fullmatch(r"/v1/businesses/([^/]+)/resync", path)
            if method == "POST" and m:
                if db.resync(unquote(m[1]), self.body().get("key")):
                    return self.send(200, {"resynced": True})
                return self.send(403, {"error": "Invalid key."})

            if method == "POST" and path == "/v1/keys/verify":
                return self.send(200, {"valid": db.verify_key(self.body().get("key"))})

            self.send(404, {"error": "Not found."})
        except db.NotFound as e:
            self.send(404, {"error": str(e)})
        except db.Invalid as e:
            self.send(400, {"error": str(e)})
        except json.JSONDecodeError:
            self.send(400, {"error": "Body must be valid JSON."})

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")

    def do_PATCH(self):
        self.handle_request("PATCH")


if __name__ == "__main__":
    db.connect().close()
    print(f"Listening on :{PORT}", flush=True)
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
