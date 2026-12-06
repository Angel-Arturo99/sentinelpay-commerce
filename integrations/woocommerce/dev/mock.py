"""Local-only contract double. Never deploy, enter real credentials or expose publicly."""
import argparse
import hmac
import json
import os
import re
import sqlite3
import uuid
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DB = os.environ.get("SP_MOCK_DB", "mock.sqlite")
TOKEN = "local-sandbox-only"
SCREEN = "https://screen.sentinel.invalid"

@contextmanager
def connect():
    with closing(sqlite3.connect(DB, timeout=5)) as db, db:
        yield db

def initialize():
    with connect() as db:
        db.execute("CREATE TABLE IF NOT EXISTS payments (id TEXT PRIMARY KEY, k TEXT UNIQUE, body TEXT, status TEXT, redeemed INTEGER DEFAULT 0)")

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, value):
        body = json.dumps(value).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        if hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + TOKEN):
            return True
        self.reply(401, {"error": "unauthorized"})
        return False

    def payment(self, row):
        pid, body, status = row
        self.reply(200, dict(json.loads(body), payment_id=pid, status=status, checkout_url=SCREEN + "/pay/" + pid))

    def do_GET(self):
        if not self.authorized():
            return
        with connect() as db:
            path = "/v1/payments/"
            row = db.execute("SELECT id, body, status FROM payments WHERE id=?", (self.path[len(path):],)).fetchone() if self.path.startswith(path) else None
            if row:
                self.payment(row)
            else:
                self.reply(404, {"error": "missing"})

    def do_POST(self):
        if not self.authorized():
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096:
                raise ValueError()
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError()
        except (ValueError, UnicodeError):
            return self.reply(400, {"error": "invalid_request"})
        with connect() as db:
            if self.path == "/v1/fulfillment/redeem":
                # A owns atomic redemption. Separate staff capability in this fixture.
                if self.headers.get("X-Staff-Token") != "local-demo-staff":
                    return self.reply(403, {"error": "staff_only"})
                    if data.get("token") != "local-demo-pickup":
                        return self.reply(403, {"error": "invalid_pickup_token"})
                changed = db.execute("UPDATE payments SET redeemed=1 WHERE id=? AND status='paid' AND redeemed=0", (data.get("payment_id"),)).rowcount
                return self.reply(200 if changed else 409, {"redeemed": bool(changed)})
            if self.path != "/v1/payments":
                return self.reply(404, {"error": "missing"})
            key = self.headers.get("Idempotency-Key", "")
            order = data.get("order_id")
            amount = data.get("amount_cents")
            try:
                uuid.UUID(key)
            except ValueError:
                return self.reply(422, {"error": "invalid_idempotency_key"})
            if (data.get("mode") != "sandbox" or data.get("merchant_id") != "store_demo"
                    or data.get("currency") != "MXN" or type(amount) is not int
                    or not 1 <= amount <= 999999999999 or not isinstance(order, str)
                    or not re.fullmatch(r"[1-9][0-9]{0,15}", order)):
                return self.reply(422, {"error": "invalid_payment"})
            body = json.dumps(data, sort_keys=True)
            db.execute("INSERT OR IGNORE INTO payments(id,k,body,status) VALUES(?,?,?,'pending')", ("mock_" + uuid.uuid4().hex, key, body))
            row = db.execute("SELECT id, body, status FROM payments WHERE k=?", (key,)).fetchone()
            if row[1] != body:
                return self.reply(409, {"error": "key_conflict"})
            self.payment(row)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18968)
    parser.add_argument("--paid", metavar="MOCK_PAYMENT_ID")
    args = parser.parse_args()
    initialize()
    if args.paid:
        with connect() as db:
            if db.execute("UPDATE payments SET status='paid' WHERE id=?", (args.paid,)).rowcount != 1:
                raise SystemExit("Unknown mock ID")
    else:
        ThreadingHTTPServer((args.bind, args.port), Handler).serve_forever()
