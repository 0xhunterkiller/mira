import hashlib
import os
import sqlite3
from datetime import datetime, timezone

DB_PATH = os.environ.get("DB_PATH", "bookings.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS businesses (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE,
    type       TEXT NOT NULL CHECK (type IN ('clinic', 'salon')),
    synced     INTEGER NOT NULL DEFAULT 1,
    key_hash   TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bookings (
    id               INTEGER PRIMARY KEY,
    business_id      INTEGER NOT NULL REFERENCES businesses(id),
    date_time        TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'booked',
    stylist          TEXT,
    client           TEXT,
    service          TEXT,
    price            INTEGER,
    doctor           TEXT,
    patient          TEXT,
    problem          TEXT,
    consultation_fee INTEGER,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
"""

FIELDS = {
    "salon": ["date_time", "stylist", "client", "service", "price"],
    "clinic": ["date_time", "doctor", "patient", "problem", "consultation_fee"],
}
OPTIONAL = {"stylist", "doctor"}
AMOUNTS = {"price", "consultation_fee"}


class NotFound(Exception):
    pass


class Invalid(Exception):
    pass


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def hash_key(key):
    return hashlib.sha256(key.encode()).hexdigest()


def get_business(conn, name):
    row = conn.execute("SELECT * FROM businesses WHERE name = ?", (name,)).fetchone()
    if row is None:
        raise NotFound(f"No business named '{name}'.")
    return row


def get_booking(conn, booking_id):
    row = conn.execute(
        "SELECT b.*, s.name AS business, s.type FROM bookings b "
        "JOIN businesses s ON s.id = b.business_id WHERE b.id = ?",
        (booking_id,),
    ).fetchone()
    if row is None:
        raise NotFound(f"No booking with id {booking_id}.")
    return row


def to_dict(row, btype):
    out = {"id": row["id"], "business": row["business"], "status": row["status"]}
    for f in FIELDS[btype]:
        out[f] = row[f]
    return out


def clean(btype, values, partial):
    allowed = FIELDS[btype]
    unknown = [k for k in values if k not in allowed]
    if unknown:
        raise Invalid(f"Unknown or read-only fields for a {btype}: {', '.join(unknown)}. "
                      f"Allowed: {', '.join(allowed)}.")
    if not partial:
        missing = [f for f in allowed if f not in OPTIONAL and values.get(f) in (None, "")]
        if missing:
            raise Invalid(f"Missing fields: {', '.join(missing)}.")
    out = {}
    for k, v in values.items():
        if k == "date_time":
            try:
                datetime.strptime(str(v), "%Y-%m-%d %H:%M")
            except ValueError:
                raise Invalid("date_time must look like 2026-12-24 15:30.")
        elif k in AMOUNTS:
            try:
                v = int(v)
            except (TypeError, ValueError):
                raise Invalid(f"{k} must be a whole number of rupees.")
            if v < 0:
                raise Invalid(f"{k} can't be negative.")
        elif k in OPTIONAL and v == "":
            v = None
        elif k not in OPTIONAL and v in (None, ""):
            raise Invalid(f"{k} can't be empty.")
        out[k] = v
    return out


def find_bookings(business, date=None, name=None):
    with connect() as conn:
        b = get_business(conn, business)
        if not b["synced"]:
            return []
        sql = ("SELECT bk.*, ? AS business FROM bookings bk WHERE business_id = ?")
        args = [b["name"], b["id"]]
        if date:
            sql += " AND date_time LIKE ?"
            args.append(f"{date}%")
        if name:
            staff, person = ("stylist", "client") if b["type"] == "salon" else ("doctor", "patient")
            sql += f" AND ({person} LIKE ? OR {staff} LIKE ?)"
            args += [f"%{name}%", f"%{name}%"]
        rows = conn.execute(sql + " ORDER BY date_time", args).fetchall()
        return [to_dict(r, b["type"]) for r in rows]


def add_booking(business, details):
    with connect() as conn:
        b = get_business(conn, business)
        values = clean(b["type"], details, partial=False)
        cols = ["business_id", "created_at", "updated_at"] + list(values)
        t = now()
        cur = conn.execute(
            f"INSERT INTO bookings ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            [b["id"], t, t] + list(values.values()),
        )
        return to_dict(get_booking(conn, cur.lastrowid), b["type"])


def change_booking(booking_id, changes):
    with connect() as conn:
        row = get_booking(conn, booking_id)
        values = clean(row["type"], changes, partial=True)
        if not values:
            raise Invalid("Nothing to change.")
        sets = ", ".join(f"{k} = ?" for k in values)
        conn.execute(f"UPDATE bookings SET {sets}, updated_at = ? WHERE id = ?",
                     list(values.values()) + [now(), booking_id])
        return to_dict(get_booking(conn, booking_id), row["type"])


def cancel_booking(booking_id):
    with connect() as conn:
        row = get_booking(conn, booking_id)
        conn.execute("UPDATE bookings SET status = 'cancelled', updated_at = ? WHERE id = ?",
                     (now(), booking_id))
        return to_dict(get_booking(conn, booking_id), row["type"])


def resync(business, key):
    with connect() as conn:
        b = get_business(conn, business)
        if hash_key(key or "") != b["key_hash"]:
            return False
        conn.execute("UPDATE businesses SET synced = 1 WHERE id = ?", (b["id"],))
        return True


def verify_key(key):
    with connect() as conn:
        row = conn.execute("SELECT 1 FROM businesses WHERE key_hash = ?",
                           (hash_key(key or ""),)).fetchone()
        return row is not None


def add_business(name, btype, key):
    if btype not in FIELDS:
        raise Invalid("Type must be clinic or salon.")
    with connect() as conn:
        try:
            conn.execute("INSERT INTO businesses (name, type, key_hash, created_at) "
                         "VALUES (?, ?, ?, ?)", (name, btype, hash_key(key), now()))
        except sqlite3.IntegrityError:
            raise Invalid(f"A business named '{name}' already exists.")


def set_key(business, key):
    with connect() as conn:
        b = get_business(conn, business)
        conn.execute("UPDATE businesses SET key_hash = ? WHERE id = ?", (hash_key(key), b["id"]))


def set_synced(business, synced):
    with connect() as conn:
        b = get_business(conn, business)
        conn.execute("UPDATE businesses SET synced = ? WHERE id = ?", (int(synced), b["id"]))


def list_businesses():
    with connect() as conn:
        rows = conn.execute("SELECT name, type, synced FROM businesses ORDER BY name").fetchall()
        return [dict(r) for r in rows]
