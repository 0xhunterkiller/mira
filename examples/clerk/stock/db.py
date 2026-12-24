# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""The warehouse database: items, stock moves and orders. SQLite, standard library only."""
import json
import os
import sqlite3
from datetime import datetime, timezone

DB_PATH = os.environ.get("DB_PATH", "stock.db")
SEED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed.json")

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    sku TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    location TEXT NOT NULL,
    qty INTEGER NOT NULL CHECK (qty >= 0),
    unit_price INTEGER NOT NULL CHECK (unit_price >= 0),
    reorder_level INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS moves (
    id INTEGER PRIMARY KEY,
    sku TEXT NOT NULL REFERENCES items(sku),
    change INTEGER NOT NULL,
    reason TEXT NOT NULL,
    at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    customer TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS order_lines (
    order_id INTEGER NOT NULL REFERENCES orders(id),
    sku TEXT NOT NULL REFERENCES items(sku),
    qty INTEGER NOT NULL,
    unit_price INTEGER NOT NULL
);
"""


class NotFound(Exception):
    pass


class Invalid(Exception):
    pass


def now(at=None):
    """The time to record: `at` (an ISO time the caller gives, such as a scenario's clock) or now."""
    if at is not None:
        if not isinstance(at, str):
            raise Invalid("at must be an ISO time.")
        try:
            return datetime.fromisoformat(at).isoformat(timespec="seconds")
        except ValueError:
            raise Invalid("at must be an ISO time.")
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def setup():
    """Create the tables, and fill them from seed.json if there are no items yet."""
    with connect() as conn:
        conn.executescript(SCHEMA)
        if conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
            for item in json.load(open(SEED)):
                conn.execute("INSERT INTO items (sku, name, location, qty, unit_price, reorder_level) "
                             "VALUES (:sku, :name, :location, :qty, :unit_price, :reorder_level)", item)


def find_items(q=None):
    with connect() as conn:
        if q:
            rows = conn.execute("SELECT * FROM items WHERE name LIKE ? OR sku LIKE ? ORDER BY sku",
                                (f"%{q}%", f"%{q}%"))
        else:
            rows = conn.execute("SELECT * FROM items ORDER BY sku")
        return [dict(r) for r in rows]


def get_item(sku, conn=None):
    own = conn is None
    conn = conn or connect()
    try:
        row = conn.execute("SELECT * FROM items WHERE sku = ?", (sku,)).fetchone()
        if not row:
            raise NotFound(f"No item with SKU {sku}.")
        return dict(row)
    finally:
        if own:
            conn.close()


def whole_number(value, name):
    if isinstance(value, bool) or not isinstance(value, int):
        raise Invalid(f"{name} must be a whole number.")
    return value


def adjust(sku, change, reason, at=None):
    """Add (positive change) or remove (negative) stock, with a reason. at: when (default now)."""
    change = whole_number(change, "change")
    if change == 0:
        raise Invalid("change can't be 0.")
    if not isinstance(reason, str) or not reason.strip():
        raise Invalid("A reason is required.")
    with connect() as conn:
        item = get_item(sku, conn)
        if item["qty"] + change < 0:
            raise Invalid(f"Only {item['qty']} of {sku} in stock.")
        conn.execute("UPDATE items SET qty = qty + ? WHERE sku = ?", (change, sku))
        conn.execute("INSERT INTO moves (sku, change, reason, at) VALUES (?, ?, ?, ?)",
                     (sku, change, reason.strip(), now(at)))
        return get_item(sku, conn)


def place_order(customer, lines, at=None):
    """lines: [{"sku": ..., "qty": ...}]. Takes the stock out, or fails without changing anything.
    at: when (default now)."""
    if not isinstance(customer, str) or not customer.strip():
        raise Invalid("A customer is required.")
    if not isinstance(lines, list) or not lines:
        raise Invalid("An order needs at least one line.")
    when = now(at)
    with connect() as conn:
        checked = []
        for line in lines:
            if not isinstance(line, dict):
                raise Invalid("Each line needs sku and qty.")
            qty = whole_number(line.get("qty"), "qty")
            if qty <= 0:
                raise Invalid("qty must be more than 0.")
            item = get_item(line.get("sku"), conn)
            checked.append((item, qty))
        needed = {}
        for item, qty in checked:
            needed[item["sku"]] = needed.get(item["sku"], 0) + qty
        for item, _ in checked:
            if needed[item["sku"]] > item["qty"]:
                raise Invalid(f"Only {item['qty']} of {item['sku']} in stock.")
        order_id = conn.execute("INSERT INTO orders (customer, created_at) VALUES (?, ?)",
                                (customer.strip(), when)).lastrowid
        for item, qty in checked:
            conn.execute("INSERT INTO order_lines (order_id, sku, qty, unit_price) VALUES (?, ?, ?, ?)",
                         (order_id, item["sku"], qty, item["unit_price"]))
            conn.execute("UPDATE items SET qty = qty - ? WHERE sku = ?", (qty, item["sku"]))
            conn.execute("INSERT INTO moves (sku, change, reason, at) VALUES (?, ?, ?, ?)",
                         (item["sku"], -qty, f"order {order_id}", when))
        return get_order(order_id, conn)


def list_moves(sku=None, since=None):
    """Stock moves, oldest first: deliveries, write-offs, orders. since: an ISO date or time."""
    sql, args = "SELECT m.id, m.sku, i.name, m.change, m.reason, m.at FROM moves m JOIN items i USING (sku)", []
    where = []
    if sku:
        where.append("m.sku = ?")
        args.append(sku)
    if since:
        where.append("m.at >= ?")
        args.append(since)
    if where:
        sql += " WHERE " + " AND ".join(where)
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY m.id", args)]


def get_order(order_id, conn=None):
    own = conn is None
    conn = conn or connect()
    try:
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not row:
            raise NotFound(f"No order {order_id}.")
        lines = [dict(r) for r in conn.execute(
            "SELECT sku, qty, unit_price FROM order_lines WHERE order_id = ?", (order_id,))]
        return {**dict(row), "lines": lines, "total": sum(l["qty"] * l["unit_price"] for l in lines)}
    finally:
        if own:
            conn.close()
