"""Mechanic bills. DEMO ONLY: the GCash step is simulated and no real money moves.

A mechanic bills the owner for work on a vehicle. The bill has a QR code that opens a practice GCash page. When the
owner pays it there, the bill becomes a service record, so the cost shows up in that vehicle's expenses by itself.

A QR code (a row in bill_codes) can be active, used or void. A void code is kept, not deleted, so scanning an old
one says "this code is no longer valid" (410) and not "not found" (404). Only a code that never existed is a 404.
"""
import re
import secrets
from datetime import datetime, timedelta, timezone

from exceptions import ConflictError, GoneError, NotFoundError, PermissionDenied, ValidationError
from services import payments, repo

QR_MINUTES = payments.QR_MINUTES
STATUSES = ("pending", "paid", "cancelled")

_SELECT = ("SELECT b.*, v.plate, v.make_model, u.full_name AS mechanic_name FROM bills b "
           "JOIN vehicles v ON v.id = b.vehicle_id LEFT JOIN users u ON u.id = b.mechanic_id")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _active_code(conn, bill_id):
    return conn.execute("SELECT * FROM bill_codes WHERE bill_id = ? AND state = 'active' ORDER BY created_at DESC LIMIT 1",
                        (bill_id,)).fetchone()


def _expires_at(created_at):
    return (datetime.fromisoformat(created_at) + timedelta(minutes=QR_MINUTES)).isoformat()


expires_at_of = _expires_at  # the page needs this too


def code_expired(code):
    return datetime.now(timezone.utc) - datetime.fromisoformat(code["created_at"]) > timedelta(minutes=QR_MINUTES)


def present(conn, row):
    """A bill as the API shows it: the QR token is never in here, only when its code is still good and when it ends."""
    item = dict(row)
    code = _active_code(conn, row["id"]) if row["status"] == "pending" else None
    live = code is not None and not code_expired(code)
    item["qr_active"] = live
    item["expires_at"] = _expires_at(code["created_at"]) if live else None
    return item


def get_bill(conn, bill_id):
    row = conn.execute(_SELECT + " WHERE b.id = ?", (bill_id,)).fetchone()
    if row is None:
        raise NotFoundError("Bill not found")
    return dict(row)


def can_see(user, bill):
    return user["role"] == "owner" or (user["role"] == "mechanic" and bill["mechanic_id"] == user["id"])


def _can_manage(user, bill):
    return can_see(user, bill)


def issue_code(conn, bill, user):
    """Make a fresh QR code for an unpaid bill. Earlier codes become void (they still say 'no longer valid')."""
    if not _can_manage(user, bill):
        raise PermissionDenied("This bill is not yours")
    if bill["status"] != "pending":
        raise ConflictError(f"This bill is already {bill['status']}")
    conn.execute("UPDATE bill_codes SET state = 'void' WHERE bill_id = ? AND state = 'active'", (bill["id"],))
    token = secrets.token_urlsafe(16)
    now = _now()
    conn.execute("INSERT INTO bill_codes (token, bill_id, state, created_at) VALUES (?, ?, 'active', ?)",
                 (token, bill["id"], now))
    conn.commit()
    return token, _expires_at(now)


def create_bill(conn, clean, user):
    """A mechanic's bill for work done. `clean` comes from validation.validate_record (cost is the amount)."""
    if user["role"] != "mechanic":
        raise PermissionDenied("Only a mechanic makes a bill")
    if clean["cost"] <= 0:
        raise ValidationError("A bill must be more than zero pesos")
    repo.get_vehicle(conn, clean["vehicle_id"])
    if clean["task_id"] is not None:
        task = conn.execute("SELECT id FROM maintenance_tasks WHERE id = ? AND vehicle_id = ?",
                            (clean["task_id"], clean["vehicle_id"])).fetchone()
        if task is None:
            raise ValidationError("That task does not belong to this vehicle")
    cur = conn.execute(
        "INSERT INTO bills (vehicle_id, mechanic_id, task_id, category, description, service_date, odometer_km, "
        "amount, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
        (clean["vehicle_id"], user["id"], clean["task_id"], clean["category"], clean["description"],
         clean["service_date"], clean["odometer_km"], clean["cost"], _now()))
    conn.commit()
    bill = get_bill(conn, cur.lastrowid)
    token, expires = issue_code(conn, bill, user)
    return present(conn, bill), token


def list_bills(conn, user, status=None, limit=100, offset=0):
    where, params = _filters(user, status)
    rows = conn.execute(_SELECT + f" {where} ORDER BY b.id DESC LIMIT ? OFFSET ?", params + (limit, offset)).fetchall()
    return [present(conn, r) for r in rows]


def count_bills(conn, user, status=None):
    where, params = _filters(user, status)
    return conn.execute(f"SELECT COUNT(*) FROM bills b {where}", params).fetchone()[0]


def _filters(user, status):
    mechanic_id = user["id"] if user["role"] == "mechanic" else None
    return ("WHERE (? IS NULL OR b.mechanic_id = ?) AND (? IS NULL OR b.status = ?)",
            (mechanic_id, mechanic_id, status, status))


def cancel_bill(conn, bill_id, user):
    bill = get_bill(conn, bill_id)
    if not _can_manage(user, bill):
        raise PermissionDenied("This bill is not yours")
    if bill["status"] != "pending":
        raise ConflictError(f"This bill is already {bill['status']}")
    conn.execute("UPDATE bills SET status = 'cancelled' WHERE id = ?", (bill_id,))
    conn.execute("UPDATE bill_codes SET state = 'void' WHERE bill_id = ? AND state = 'active'", (bill_id,))
    conn.commit()
    return present(conn, get_bill(conn, bill_id))


def qr_token_for(conn, bill, user):
    """The token inside the QR picture for the live code, for the owner or the mechanic who made the bill."""
    if not _can_manage(user, bill):
        raise PermissionDenied("This bill is not yours")
    if bill["status"] != "pending":
        raise ConflictError(f"This bill is already {bill['status']}")
    code = _active_code(conn, bill["id"])
    if code is None or code_expired(code):
        raise ConflictError("This QR code is no longer valid. Make a new one")
    return code["token"]


# ---------- the practice GCash page ----------
def code_by_token(conn, token):
    """The code and its bill. Raises 404 only if the code never existed."""
    code = conn.execute("SELECT * FROM bill_codes WHERE token = ?", (token,)).fetchone()
    if code is None:
        raise NotFoundError("This payment code was not found")
    return dict(code), get_bill(conn, code["bill_id"])


def code_problem(code, bill):
    """Why this code cannot be paid, or None when it can. Used by the page and by the approve step."""
    if bill["status"] == "paid" and code["state"] == "used":
        return "paid"
    if code["state"] != "active" or bill["status"] != "pending":
        return "void"
    if code_expired(code):
        return "expired"
    return None


def approve(conn, token, pin):
    """Any 4 digit PIN pays. 0000 pretends the wallet is empty: that code is voided and the bill stays unpaid."""
    code, bill = code_by_token(conn, token)
    problem = code_problem(code, bill)
    if problem == "paid":
        raise ConflictError("This bill is already paid")
    if problem:
        raise GoneError("This code is no longer valid. Ask for a new QR code" if problem == "void"
                        else "This QR code expired. Ask for a new one")
    if not re.fullmatch(r"\d{4}", str(pin or "")):
        raise ValidationError("Enter a 4 digit PIN (any 4 digits work in this demo)")
    if str(pin) == payments.DECLINED_SUFFIX:
        conn.execute("UPDATE bill_codes SET state = 'void' WHERE token = ?", (token,))
        conn.commit()
        raise GoneError("GCash declined the payment: not enough balance (demo: PIN 0000 always fails). "
                        "This code is no longer valid, so ask for a new QR code")
    record = repo.insert_record(conn, {
        "vehicle_id": bill["vehicle_id"], "task_id": bill["task_id"], "category": bill["category"],
        "description": bill["description"], "service_date": bill["service_date"],
        "odometer_km": bill["odometer_km"], "cost": bill["amount"]}, mechanic_id=bill["mechanic_id"])
    reference = "BILL-" + secrets.token_hex(4).upper()
    conn.execute("UPDATE bills SET status = 'paid', reference = ?, paid_at = ?, record_id = ? WHERE id = ?",
                 (reference, _now(), record["id"], bill["id"]))
    conn.execute("UPDATE bill_codes SET state = 'used' WHERE token = ?", (token,))
    conn.execute("UPDATE bill_codes SET state = 'void' WHERE bill_id = ? AND state = 'active'", (bill["id"],))
    conn.commit()
    return {**present(conn, get_bill(conn, bill["id"])), "wallet": payments.demo_wallet(token, bill["amount"])}
