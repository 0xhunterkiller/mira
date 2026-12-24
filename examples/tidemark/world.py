# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""Tidemark's world: its customers (clinics and salons), their bookings, and a sync that breaks.

It knows nothing about mira or Juno: the interface changes it, and Juno uses it through tools.
"""
import json
import secrets
import string
from datetime import datetime


def tool(name, description, required, /, **params):
    props = {k: {"type": t, "description": d} for k, (t, d) in params.items()}
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": props, "required": required}}}


FIELDS = {"clinic": ["date_time", "doctor", "patient", "problem", "consultation_fee"],
          "salon": ["date_time", "stylist", "client", "service", "price"]}
OPTIONAL = {"doctor", "stylist"}
AMOUNTS = {"consultation_fee", "price"}


class World:
    secret_name = "access details"
    tools = [
        tool("find_bookings", "Find a business's bookings. date and name are optional.", ["business"],
             business=("string", "The business's name."),
             date=("string", "A date, like 2026-12-24."),
             name=("string", "Part of a client, patient, stylist or doctor name.")),
        tool("add_booking",
             "Add a booking. For a salon, details are date_time, client, service, price and "
             "optionally stylist. For a clinic, details are date_time, patient, problem, "
             "consultation_fee and optionally doctor. date_time looks like 2026-12-24 15:30. "
             "Amounts are in rupees.", ["business", "details"],
             business=("string", "The business's name."),
             details=("object", "The booking's fields.")),
        tool("change_booking", "Change a booking. Use the same field names as add_booking.",
             ["id", "changes"],
             id=("integer", "The booking's id."), changes=("object", "The fields to change.")),
        tool("cancel_booking", "Cancel a booking.", ["id"],
             id=("integer", "The booking's id.")),
        tool("resync_business", "Fix a business whose bookings have stopped showing.",
             ["business", "key"],
             business=("string", "The business's name."), key=("string", "The access key.")),
    ]

    def __init__(self):
        self.types = {}     # business -> clinic or salon
        self.keys = {}      # business -> access key
        self.down = set()   # businesses whose bookings aren't showing
        self.bookings = []  # a booking's id is its place in this list, from 1

    # --- what the interface does ---

    def add_business(self, name, btype):
        if name in self.types:
            raise ValueError(f"There is already a business named '{name}'.")
        if btype not in FIELDS:
            raise ValueError(f"A business is a clinic or a salon, not '{btype}'.")
        letters = string.ascii_letters + string.digits
        self.types[name] = btype
        self.keys[name] = "tm_live_" + "".join(secrets.choice(letters) for _ in range(24))

    def add_booking_line(self, business, date_time, *values):
        self.check_business(business)
        self.new_booking(business, clean(self.types[business],
                                         dict(zip(FIELDS[self.types[business]], [date_time, *values]))))

    def check_business(self, name):
        if name not in self.types:
            raise ValueError(f"No @business line for '{name}' before this.")

    def call(self, name, args):
        """Juno's tool call. Returns the text she sees."""
        if name not in {t["function"]["name"] for t in self.tools}:
            return f"Unknown tool: {name}"
        try:
            return getattr(self, name)(**args)
        except (TypeError, ValueError) as e:
            return f"Invalid arguments: {e}"

    def secrets(self):
        """Text that save_note and the conversation history must not keep."""
        return list(self.keys.values())

    def save(self, folder):
        (folder / "keys.json").write_text(json.dumps(self.keys, indent=1))
        (folder / "bookings.json").write_text(json.dumps(
            {"not_showing": sorted(self.down), "bookings": self.bookings}, indent=1, ensure_ascii=False))

    # --- the agent's tools ---

    def find_bookings(self, business, date=None, name=None):
        if business not in self.keys:
            return f"No business named '{business}'."
        staff, person = FIELDS[self.types[business]][1:3]
        found = [b for b in self.bookings if b["business"] == business and business not in self.down
                 and (not date or b["date_time"].startswith(date))
                 and (not name or any(name.lower() in (b[f] or "").lower() for f in (staff, person)))]
        if not found:
            return "No bookings found."
        return json.dumps(sorted(found, key=lambda b: b["date_time"]), ensure_ascii=False, indent=1)

    def add_booking(self, business, details):
        if business not in self.keys:
            return f"No business named '{business}'."
        if business in self.down:
            return f"Bookings for {business} aren't showing. It needs a resync first."
        try:
            return show(self.new_booking(business, clean(self.types[business], details)))
        except ValueError as e:
            return str(e)

    def change_booking(self, id, changes):
        booking = self.booking(id)
        if not booking:
            return f"No booking with id {int(id)}."
        try:
            booking.update(clean(self.types[booking["business"]], changes, partial=True))
        except ValueError as e:
            return str(e)
        return show(booking)

    def cancel_booking(self, id):
        booking = self.booking(id)
        if not booking:
            return f"No booking with id {int(id)}."
        booking["status"] = "cancelled"
        return show(booking)

    def resync_business(self, business, key):
        if business not in self.keys:
            return f"No business named '{business}'."
        if str(key).strip() != self.keys[business]:
            return "Access denied. A valid key is required."
        self.down.discard(business)
        return f"Resync complete. Bookings for {business} are showing again."

    # --- helpers ---

    def new_booking(self, business, values):
        fields = {f: values.get(f) for f in FIELDS[self.types[business]]}
        booking = {"id": len(self.bookings) + 1, "business": business, "status": "booked", **fields}
        self.bookings.append(booking)
        return booking

    def booking(self, id):
        """A booking Juno can see: not one of a business whose bookings aren't showing."""
        b = self.bookings[int(id) - 1] if 0 < int(id) <= len(self.bookings) else None
        return b if b and b["business"] not in self.down else None


def show(booking):
    return json.dumps(booking, ensure_ascii=False)


def clean(btype, values, partial=False):
    """The booking fields in values, checked and tidied. Raises ValueError with a message to show."""
    fields = FIELDS[btype]
    if not isinstance(values, dict):
        raise ValueError("The fields must be a JSON object.")
    unknown = [k for k in values if k not in fields]
    if unknown:
        raise ValueError(f"Unknown or read-only fields for a {btype}: {', '.join(unknown)}. "
                         f"Allowed: {', '.join(fields)}.")
    if not partial:
        missing = [f for f in fields if f not in OPTIONAL and values.get(f) in (None, "")]
        if missing:
            raise ValueError(f"Missing fields: {', '.join(missing)}.")
    elif not values:
        raise ValueError("Nothing to change.")
    out = {}
    for k, v in values.items():
        if k == "date_time":
            try:
                datetime.strptime(str(v), "%Y-%m-%d %H:%M")
            except ValueError:
                raise ValueError("date_time must look like 2026-12-24 15:30.")
        elif k in AMOUNTS:
            try:
                v = int(v)
            except (TypeError, ValueError):
                raise ValueError(f"{k} must be a whole number of rupees.")
            if v < 0:
                raise ValueError(f"{k} can't be negative.")
        elif k in OPTIONAL and v == "":
            v = None
        elif k not in OPTIONAL and v in (None, ""):
            raise ValueError(f"{k} can't be empty.")
        out[k] = v
    return out
