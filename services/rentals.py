"""Rentals: price, availability and the booking life cycle.

Status flow: a renter's request starts as pending. A rental can only be completed once it is fully paid (part payments are fine until then). The owner confirms or rejects it. A confirmed rental
ends as completed (vehicle returned) or cancelled. A booking the owner enters for a walk-in customer
starts as confirmed. Only confirmed rentals block dates, so two renters can ask for the same days and
the owner picks one.
"""
from datetime import date, datetime, timezone

from exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError

MAX_RENTAL_DAYS = 30
STATUSES = ("pending", "confirmed", "completed", "cancelled", "rejected")
OWNER_MOVES = {"pending": {"confirmed", "rejected", "cancelled"}, "confirmed": {"completed", "cancelled"}}
RENTER_MOVES = {"pending": {"cancelled"}}

_PAID = "(SELECT COALESCE(SUM(p.amount), 0) FROM payments p WHERE p.rental_id = r.id AND p.status = 'paid')"
_SELECT = (
    "SELECT r.*, v.plate, v.make_model, v.kind, "
    f"ROUND({_PAID}, 2) AS paid_amount, ROUND(r.total_price - {_PAID}, 2) AS balance, "
    "(SELECT MAX(p.id) FROM payments p WHERE p.rental_id = r.id AND p.status = 'paid') AS payment_id, "
    f"CASE WHEN {_PAID} >= r.total_price - 0.005 THEN 'paid' WHEN {_PAID} > 0 THEN 'partial' "
    "WHEN EXISTS (SELECT 1 FROM payments p WHERE p.rental_id = r.id AND p.status = 'refunded') THEN 'refunded' "
    "ELSE 'unpaid' END AS payment_status "
    "FROM rentals r JOIN vehicles v ON v.id = r.vehicle_id")


# ---------- pricing ----------
def rental_days(start, end):
    """Days charged. The first and the last day both count: 10 Dec to 12 Dec is 3 days."""
    return (end - start).days + 1


def quote(daily_rate, start, end):
    days = rental_days(start, end)
    return {"days": days, "daily_rate": daily_rate, "total": round(days * daily_rate, 2)}


# ---------- availability ----------
def find_conflict(conn, vehicle_id, start_iso, end_iso, exclude_id=None):
    """The confirmed rental that overlaps these dates, or None. Two ranges overlap when each starts before the other ends."""
    row = conn.execute(
        "SELECT id, start_date, end_date FROM rentals WHERE vehicle_id = ? AND status = 'confirmed' "
        "AND start_date <= ? AND end_date >= ? AND id != ? ORDER BY start_date LIMIT 1",
        (vehicle_id, end_iso, start_iso, exclude_id if exclude_id is not None else -1),
    ).fetchone()
    return dict(row) if row else None


def booked_ranges(conn, vehicle_id, today):
    """Confirmed rentals that have not ended yet, soonest first (shown on the vehicle's QR page)."""
    rows = conn.execute(
        "SELECT start_date, end_date FROM rentals WHERE vehicle_id = ? AND status = 'confirmed' "
        "AND end_date >= ? ORDER BY start_date", (vehicle_id, today.isoformat()))
    return [dict(r) for r in rows]


def income(conn, vehicle_id):
    """Money earned from this vehicle: confirmed and completed rentals."""
    row = conn.execute(
        "SELECT COUNT(*) AS bookings, COALESCE(SUM(total_price), 0) AS total FROM rentals "
        "WHERE vehicle_id = ? AND status IN ('confirmed', 'completed')", (vehicle_id,)).fetchone()
    paid = conn.execute(
        "SELECT COALESCE(SUM(p.amount), 0) FROM payments p JOIN rentals r ON r.id = p.rental_id "
        "WHERE r.vehicle_id = ? AND p.status = 'paid'", (vehicle_id,)).fetchone()[0]
    return {"bookings": row["bookings"], "total": round(row["total"], 2), "collected": round(paid, 2)}


def _require_free(conn, vehicle_id, start_iso, end_iso, exclude_id=None):
    clash = find_conflict(conn, vehicle_id, start_iso, end_iso, exclude_id)
    if clash:
        raise ConflictError(f"Already booked from {clash['start_date']} to {clash['end_date']}")


def availability(conn, vehicle, start, end):
    """Everything the booking form shows before the person commits: price and whether the dates are free."""
    result = quote(vehicle["daily_rate"], start, end)
    clash = find_conflict(conn, vehicle["id"], start.isoformat(), end.isoformat())
    result.update(vehicle_id=vehicle["id"], plate=vehicle["plate"], rentable=vehicle["daily_rate"] > 0,
                  available=clash is None, conflict=clash)
    return result


# ---------- reading ----------
def get_rental(conn, rental_id):
    row = conn.execute(_SELECT + " WHERE r.id = ?", (rental_id,)).fetchone()
    if row is None:
        raise NotFoundError("Rental not found")
    return dict(row)


def _filters(renter_id, status):
    return ("WHERE (? IS NULL OR r.renter_id = ?) AND (? IS NULL OR r.status = ?)",
            (renter_id, renter_id, status, status))


def list_rentals(conn, renter_id=None, status=None, limit=100, offset=0):
    where, params = _filters(renter_id, status)
    cur = conn.execute(_SELECT + f" {where} ORDER BY r.start_date DESC, r.id DESC LIMIT ? OFFSET ?",
                       params + (limit, offset))
    return [dict(r) for r in cur.fetchall()]


def count_rentals(conn, renter_id=None, status=None):
    where, params = _filters(renter_id, status)
    return conn.execute(f"SELECT COUNT(*) FROM rentals r {where}", params).fetchone()[0]


# ---------- writing ----------
def create_rental(conn, vehicle, clean, renter=None):
    """A renter's request is pending and in their name. Without `renter` it is the owner booking a walk-in: confirmed."""
    if vehicle["daily_rate"] <= 0:
        raise ValidationError("This vehicle is not available for rent")
    _require_free(conn, vehicle["id"], clean["start_date"], clean["end_date"])
    price = quote(vehicle["daily_rate"], date.fromisoformat(clean["start_date"]), date.fromisoformat(clean["end_date"]))
    cur = conn.execute(
        "INSERT INTO rentals (vehicle_id, renter_id, customer_name, start_date, end_date, days, daily_rate, "
        "total_price, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (vehicle["id"], renter["id"] if renter else None,
         renter["full_name"] if renter else clean["customer_name"],
         clean["start_date"], clean["end_date"], price["days"], price["daily_rate"], price["total"],
         "pending" if renter else "confirmed", datetime.now(timezone.utc).isoformat(timespec="seconds")))
    conn.commit()
    return get_rental(conn, cur.lastrowid)


def change_status(conn, rental_id, new_status, user, today):
    """Move a rental to a new status if this person is allowed to and the move makes sense."""
    if new_status not in STATUSES:
        raise ValidationError("Status must be one of: " + ", ".join(STATUSES))
    rental = get_rental(conn, rental_id)
    if user["role"] == "renter":
        if rental["renter_id"] != user["id"]:
            raise PermissionDenied("This booking is not yours")
        moves = RENTER_MOVES
    else:
        moves = OWNER_MOVES
    if new_status not in moves.get(rental["status"], set()):
        raise ConflictError(f"A {rental['status']} booking cannot become {new_status}")
    if new_status == "confirmed":
        _require_free(conn, rental["vehicle_id"], rental["start_date"], rental["end_date"], exclude_id=rental_id)
    if new_status == "completed" and rental["start_date"] > today.isoformat():
        raise ValidationError("This rental has not started yet")
    if new_status == "completed" and rental["balance"] > 0.005:  # a part payment is fine, but the booking cannot close until it is all paid
        raise ConflictError(f"This booking still has a balance of {rental['balance']:.2f} pesos. It must be fully paid before it is marked returned")
    conn.execute("UPDATE rentals SET status = ? WHERE id = ?", (new_status, rental_id))
    if new_status in ("cancelled", "rejected"):  # a QR still waiting for a scan is no longer good
        conn.execute("UPDATE payments SET status = 'failed' WHERE rental_id = ? AND status = 'pending'", (rental_id,))
    if new_status in ("cancelled", "rejected"):  # money already paid or held goes back (demo: just marked refunded)
        conn.execute("UPDATE payments SET status = 'refunded' WHERE rental_id = ? AND status = 'paid'", (rental_id,))
    conn.commit()
    return get_rental(conn, rental_id)
