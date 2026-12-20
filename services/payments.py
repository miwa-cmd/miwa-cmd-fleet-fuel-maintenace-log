"""Payments for rentals. DEMO ONLY: the GCash steps are simulated and no real money or account is touched.

Paying in parts: the first payment must be at least a 30% down payment (or the full amount). After that any amount
from 100 pesos up works, or whatever is left. The owner can record any cash amount. The balance is the booking's total
minus everything paid, and a payment can never be more than the balance.

A renter can pay as soon as they book. Money paid on a pending booking is held: it counts as collected only after the
owner confirms, and it goes back (refunded) if the owner rejects it or the renter cancels.

Two ways to pay with GCash (both simulated):
  QR     a QR code opens a practice GCash page on the phone. The renter types any 4 digit PIN to approve.
  QR too, the other way round: the owner shows a QR at the counter and the customer pays it (start_collect).
  number the renter gives a mobile number, the server makes a 6 digit code (real GCash would SMS it, the demo shows it
         on screen) and the renter types it back.
For either way, a number or PIN ending in 0000 pretends the wallet has too little balance, to show a failed payment.
"""
import hashlib
import hmac
import math
import re
import secrets
from datetime import datetime, timedelta, timezone

from exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from services import rentals

MAX_OTP_ATTEMPTS = 3
DECLINED_SUFFIX = "0000"
PAYABLE_RENTAL_STATUSES = ("pending", "confirmed", "completed")  # pending: the money is held until the owner answers
MIN_DOWNPAYMENT_RATE = 0.30
MIN_PART = 100.0
QR_MINUTES = 15

_SELECT = ("SELECT p.*, r.vehicle_id, r.customer_name, r.renter_id, r.start_date, r.end_date, r.days, r.total_price, "
           "v.plate, v.make_model FROM payments p JOIN rentals r ON r.id = p.rental_id "
           "JOIN vehicles v ON v.id = r.vehicle_id")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _hash_code(payment_id, code):
    return hashlib.sha256(f"{payment_id}:{code}".encode()).hexdigest()


def _peso(amount):
    return f"\u20b1{amount:,.2f}"


def present(row):
    """A payment as the API shows it: never the code hash or QR token, and only the last 4 digits of the number."""
    item = {k: v for k, v in dict(row).items() if k not in ("otp_hash", "mobile_last4", "attempts", "qr_token")}
    if row["channel"] == "qr" and row["status"] == "pending":
        item["expires_at"] = (datetime.fromisoformat(row["created_at"]) + timedelta(minutes=QR_MINUTES)).isoformat()
    item["mobile_masked"] = f"\u2022\u2022\u2022\u2022 \u2022\u2022\u2022 {row['mobile_last4']}" if row["mobile_last4"] else None
    return item


def demo_wallet(token, amount):
    """The pretend GCash balance on the phone that scans a code. Always enough for the amount, never real money.

    It is worked out from the code itself, so the page and the result of the payment show the same numbers.
    """
    extra = int(hashlib.sha256(token.encode()).hexdigest()[:6], 16) % 4500
    before = round(float(amount) + 500 + extra, 2)
    return {"before": before, "after": round(before - float(amount), 2)}


def get_payment(conn, payment_id):
    row = conn.execute(_SELECT + " WHERE p.id = ?", (payment_id,)).fetchone()
    if row is None:
        raise NotFoundError("Payment not found")
    return dict(row)


def get_by_token(conn, token):
    row = conn.execute(_SELECT + " WHERE p.qr_token = ?", (token,)).fetchone()
    if row is None:
        raise NotFoundError("This payment code was not found")
    return dict(row)


def paid_total(conn, rental_id):
    return round(conn.execute("SELECT COALESCE(SUM(amount), 0) FROM payments WHERE rental_id = ? AND status = 'paid'",
                              (rental_id,)).fetchone()[0], 2)


def plan(conn, rental):
    """Numbers for the checkout screen: what is paid, what is left, and the smallest first payment."""
    paid = paid_total(conn, rental["id"])
    balance = round(rental["total_price"] - paid, 2)
    first = round(rental["total_price"] * MIN_DOWNPAYMENT_RATE, 2) if paid == 0 else None
    return {"total": rental["total_price"], "paid": paid, "balance": balance, "down_payment": first,
            "min_part": min(MIN_PART, balance)}


def _check_payable(conn, rental):
    if rental["status"] not in PAYABLE_RENTAL_STATUSES:
        raise ConflictError("This booking is closed, so it cannot be paid")
    if plan(conn, rental)["balance"] <= 0.005:
        raise ConflictError("This booking is already fully paid")


def check_amount(conn, rental, amount, owner=False):
    """The amount to charge now. Blank means the whole balance. Raises if it is too small or more than the balance."""
    _check_payable(conn, rental)
    info = plan(conn, rental)
    balance = info["balance"]
    if amount in (None, ""):
        return balance
    try:
        amount = round(float(amount), 2)
    except (TypeError, ValueError):
        raise ValidationError("Amount must be a number") from None
    if not math.isfinite(amount) or amount <= 0:
        raise ValidationError("Amount must be more than zero")
    if amount > balance + 0.005:
        raise ValidationError(f"The balance is only {_peso(balance)}")
    if not owner and amount < balance - 0.005:
        if info["paid"] == 0:
            smallest = min(info["down_payment"], balance)
            if amount < smallest - 0.005:
                raise ValidationError(f"The first payment must be at least {_peso(smallest)} (a 30% down payment) or the full amount")
        elif amount < info["min_part"] - 0.005:
            raise ValidationError(f"The smallest payment is {_peso(info['min_part'])}, or the full balance")
    return min(amount, balance)


def _renter_only(rental, user):
    if user["role"] != "renter" or rental["renter_id"] != user["id"]:
        raise PermissionDenied("Only the renter who booked can pay with GCash")


def _void_pending(conn, rental_id):
    conn.execute("UPDATE payments SET status = 'failed' WHERE rental_id = ? AND status = 'pending'", (rental_id,))


# ---------- GCash demo, way 1: scan a QR with the phone ----------
def start_qr(conn, rental, user, amount=None):
    """Returns (payment, token). The token goes inside the QR link and is never shown in lists."""
    _renter_only(rental, user)
    charge = check_amount(conn, rental, amount)
    _void_pending(conn, rental["id"])
    token = secrets.token_urlsafe(16)
    cur = conn.execute(
        "INSERT INTO payments (rental_id, user_id, method, amount, status, channel, qr_token, created_at) "
        "VALUES (?, ?, 'gcash', ?, 'pending', 'qr', ?, ?)", (rental["id"], user["id"], charge, token, _now()))
    conn.commit()
    return present(get_payment(conn, cur.lastrowid)), token


def start_collect(conn, rental, user, amount=None):
    """The owner shows a QR at the counter and the customer pays it with their phone. Any amount up to the balance."""
    if user["role"] != "owner":
        raise PermissionDenied("Only the owner collects payments at the counter")
    charge = check_amount(conn, rental, amount, owner=True)
    _void_pending(conn, rental["id"])
    token = secrets.token_urlsafe(16)
    cur = conn.execute(
        "INSERT INTO payments (rental_id, user_id, method, amount, status, channel, qr_token, created_at) "
        "VALUES (?, ?, 'gcash', ?, 'pending', 'qr', ?, ?)", (rental["id"], user["id"], charge, token, _now()))
    conn.commit()
    return present(get_payment(conn, cur.lastrowid)), token


def qr_expired(payment):
    created = datetime.fromisoformat(payment["created_at"])
    return datetime.now(timezone.utc) - created > timedelta(minutes=QR_MINUTES)


def approve_qr(conn, token, pin):
    """The practice GCash page on the phone: any 4 digit PIN approves, 0000 pretends the wallet is empty."""
    payment = get_by_token(conn, token)
    if payment["channel"] != "qr":
        raise NotFoundError("This payment code was not found")
    if payment["status"] != "pending":
        raise ConflictError(f"This payment is already {payment['status']}")
    if qr_expired(payment):
        conn.execute("UPDATE payments SET status = 'failed' WHERE id = ?", (payment["id"],))
        conn.commit()
        raise ConflictError("This QR code expired. Go back and start the payment again")
    if not re.fullmatch(r"\d{4}", str(pin or "")):
        raise ValidationError("Enter a 4 digit PIN (any 4 digits work in this demo)")
    rental = rentals.get_rental(conn, payment["rental_id"])
    _check_payable(conn, rental)
    if payment["amount"] > plan(conn, rental)["balance"] + 0.005:
        conn.execute("UPDATE payments SET status = 'failed' WHERE id = ?", (payment["id"],))
        conn.commit()
        raise ConflictError("The balance changed. Please start the payment again")
    if str(pin) == DECLINED_SUFFIX:
        conn.execute("UPDATE payments SET status = 'failed' WHERE id = ?", (payment["id"],))
        conn.commit()
        raise ConflictError("GCash declined the payment: not enough balance (demo: PIN 0000 always fails)")
    conn.execute("UPDATE payments SET status = 'paid', reference = ?, paid_at = ? WHERE id = ?",
                 ("DEMO-" + secrets.token_hex(4).upper(), _now(), payment["id"]))
    conn.commit()
    return {**present(get_payment(conn, payment["id"])), "wallet": demo_wallet(token, payment["amount"])}


# ---------- GCash demo, way 2: mobile number and a code ----------
def start_number(conn, rental, user, mobile, amount=None):
    """Step 1: renter gives a number. Returns the new pending payment plus the demo code to show on screen."""
    _renter_only(rental, user)
    charge = check_amount(conn, rental, amount)
    _void_pending(conn, rental["id"])
    cur = conn.execute(
        "INSERT INTO payments (rental_id, user_id, method, amount, status, channel, mobile_last4, created_at) "
        "VALUES (?, ?, 'gcash', ?, 'pending', 'number', ?, ?)",
        (rental["id"], user["id"], charge, mobile[-4:], _now()))
    code = f"{secrets.randbelow(10**6):06d}"
    conn.execute("UPDATE payments SET otp_hash = ? WHERE id = ?", (_hash_code(cur.lastrowid, code), cur.lastrowid))
    conn.commit()
    return {**present(get_payment(conn, cur.lastrowid)), "demo_otp": code}


def confirm_gcash(conn, payment_id, user, code):
    """Step 2: renter types the code. Right code pays, wrong code counts an attempt, three misses cancel it."""
    payment = get_payment(conn, payment_id)
    if payment["method"] != "gcash" or payment["channel"] != "number" or payment["renter_id"] != user["id"]:
        raise PermissionDenied("This payment is not yours")
    if payment["status"] != "pending":
        raise ConflictError(f"This payment is already {payment['status']}. Start a new one")
    rental = rentals.get_rental(conn, payment["rental_id"])
    _check_payable(conn, rental)
    if not hmac.compare_digest(payment["otp_hash"] or "", _hash_code(payment_id, str(code or "").strip())):
        attempts = payment["attempts"] + 1
        left = MAX_OTP_ATTEMPTS - attempts
        conn.execute("UPDATE payments SET attempts = ?, status = ? WHERE id = ?",
                     (attempts, "failed" if left <= 0 else "pending", payment_id))
        conn.commit()
        if left <= 0:
            raise ValidationError("Too many wrong codes. Please start the payment again")
        raise ValidationError(f"Wrong code. {left} {'try' if left == 1 else 'tries'} left")
    if payment["amount"] > plan(conn, rental)["balance"] + 0.005:
        conn.execute("UPDATE payments SET status = 'failed' WHERE id = ?", (payment_id,))
        conn.commit()
        raise ConflictError("The balance changed. Please start the payment again")
    if payment["mobile_last4"] == DECLINED_SUFFIX:
        conn.execute("UPDATE payments SET status = 'failed' WHERE id = ?", (payment_id,))
        conn.commit()
        raise ConflictError("GCash declined the payment: not enough balance (demo: numbers ending in 0000 always fail)")
    conn.execute("UPDATE payments SET status = 'paid', reference = ?, paid_at = ? WHERE id = ?",
                 ("DEMO-" + secrets.token_hex(4).upper(), _now(), payment_id))
    conn.commit()
    return present(get_payment(conn, payment_id))


# ---------- cash, recorded by the owner ----------
def record_cash(conn, rental, user, amount=None):
    """The owner took cash (a walk-in, or a renter who paid at the counter). Any amount up to the balance."""
    if user["role"] != "owner":
        raise PermissionDenied("Only the owner records cash payments")
    charge = check_amount(conn, rental, amount, owner=True)
    cur = conn.execute(
        "INSERT INTO payments (rental_id, user_id, method, amount, status, channel, created_at, paid_at) "
        "VALUES (?, ?, 'cash', ?, 'paid', 'cash', ?, ?)", (rental["id"], user["id"], charge, _now(), _now()))
    conn.execute("UPDATE payments SET reference = ? WHERE id = ?", (f"CASH-{cur.lastrowid:05d}", cur.lastrowid))
    conn.commit()
    return present(get_payment(conn, cur.lastrowid))


def can_see(user, payment):
    return user["role"] == "owner" or (user["role"] == "renter" and payment["renter_id"] == user["id"])


# ---------- lists and totals ----------
def _filters(renter_id, status):
    return ("WHERE (? IS NULL OR r.renter_id = ?) AND p.status != 'pending' AND (? IS NULL OR p.status = ?)",
            (renter_id, renter_id, status, status))


def list_payments(conn, renter_id=None, status=None, limit=100, offset=0):
    where, params = _filters(renter_id, status)
    cur = conn.execute(_SELECT + f" {where} ORDER BY p.id DESC LIMIT ? OFFSET ?", params + (limit, offset))
    return [present(r) for r in cur.fetchall()]


def count_payments(conn, renter_id=None, status=None):
    where, params = _filters(renter_id, status)
    return conn.execute(f"SELECT COUNT(*) FROM payments p JOIN rentals r ON r.id = p.rental_id {where}", params).fetchone()[0]


def summary(conn):
    held = conn.execute(
        "SELECT COALESCE(SUM(p.amount), 0) FROM payments p JOIN rentals r ON r.id = p.rental_id "
        "WHERE p.status = 'paid' AND r.status = 'pending'").fetchone()[0]
    row = conn.execute(
        "SELECT COALESCE(SUM(CASE WHEN status = 'paid' THEN amount END), 0) AS collected, "
        "COALESCE(SUM(CASE WHEN status = 'refunded' THEN amount END), 0) AS refunded, "
        "COALESCE(SUM(CASE WHEN status = 'paid' AND method = 'gcash' THEN amount END), 0) AS gcash, "
        "COALESCE(SUM(CASE WHEN status = 'paid' AND method = 'cash' THEN amount END), 0) AS cash, "
        "COUNT(CASE WHEN status = 'paid' THEN 1 END) AS payments FROM payments").fetchone()
    result = {k: round(row[k], 2) if k != "payments" else row[k] for k in row.keys()}
    result["held"] = round(held, 2)  # paid on a booking the owner has not answered yet: still returnable
    return result
