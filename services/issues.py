"""Maintenance requests: a driver notices a problem and reports it, the mechanic or owner answers.

Status flow: open, then in progress, then done. The mechanic or owner may also decline (a reason is
required, so the driver knows why). A driver can cancel their own request while it is still open.
"""
from datetime import datetime, timezone

from exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from services import repo

STATUSES = ("open", "in_progress", "done", "declined", "cancelled")
STAFF_MOVES = {"open": {"in_progress", "done", "declined"}, "in_progress": {"done", "declined"}}
DRIVER_MOVES = {"open": {"cancelled"}}
MAX_OPEN_PER_VEHICLE = 5

_SELECT = ("SELECT q.*, v.plate, v.make_model, u.full_name AS reporter_name, h.full_name AS handler_name "
           "FROM maintenance_requests q JOIN vehicles v ON v.id = q.vehicle_id "
           "LEFT JOIN users u ON u.id = q.reporter_id LEFT JOIN users h ON h.id = q.handler_id")
_ORDER = ("ORDER BY CASE q.status WHEN 'open' THEN 0 WHEN 'in_progress' THEN 1 ELSE 2 END, "
          "CASE q.urgency WHEN 'urgent' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END, q.id DESC")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_request(conn, request_id):
    row = conn.execute(_SELECT + " WHERE q.id = ?", (request_id,)).fetchone()
    if row is None:
        raise NotFoundError("Request not found")
    return dict(row)


def _where(vehicle_ids, status, vehicle_id):
    scope, params = repo.vehicle_filter("q.vehicle_id", vehicle_id, vehicle_ids)
    return f"WHERE {scope} AND (? IS NULL OR q.status = ?)", params + [status, status]


def list_requests(conn, vehicle_ids=None, status=None, vehicle_id=None, limit=100, offset=0):
    where, params = _where(vehicle_ids, status, vehicle_id)
    cur = conn.execute(_SELECT + f" {where} {_ORDER} LIMIT ? OFFSET ?", params + [limit, offset])
    return [dict(r) for r in cur.fetchall()]


def count_requests(conn, vehicle_ids=None, status=None, vehicle_id=None, urgency=None):
    where, params = _where(vehicle_ids, status, vehicle_id)
    if urgency:
        where += " AND q.urgency = ?"
        params = params + [urgency]
    return conn.execute(f"SELECT COUNT(*) FROM maintenance_requests q {where}", params).fetchone()[0]


def create_request(conn, clean, user):
    repo.get_vehicle(conn, clean["vehicle_id"])
    open_now = conn.execute(
        "SELECT COUNT(*) FROM maintenance_requests WHERE vehicle_id = ? AND status IN ('open', 'in_progress')",
        (clean["vehicle_id"],)).fetchone()[0]
    if open_now >= MAX_OPEN_PER_VEHICLE:
        raise ConflictError(f"This vehicle already has {MAX_OPEN_PER_VEHICLE} requests waiting. Please wait for the mechanic")
    now = _now()
    cur = conn.execute(
        "INSERT INTO maintenance_requests (vehicle_id, reporter_id, description, urgency, status, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, 'open', ?, ?)",
        (clean["vehicle_id"], user["id"], clean["description"], clean["urgency"], now, now))
    conn.commit()
    return get_request(conn, cur.lastrowid)


def change_status(conn, request_id, new_status, response, user):
    if new_status not in STATUSES:
        raise ValidationError("Status must be one of: " + ", ".join(STATUSES))
    item = get_request(conn, request_id)
    if user["role"] == "driver":
        if item["reporter_id"] != user["id"]:
            raise PermissionDenied("You can only change your own requests")
        moves = DRIVER_MOVES
    elif user["role"] in ("owner", "mechanic"):
        moves = STAFF_MOVES
    else:
        raise PermissionDenied("Your account type cannot answer requests")
    if new_status not in moves.get(item["status"], set()):
        raise ConflictError(f"A {item['status'].replace('_', ' ')} request cannot become {new_status.replace('_', ' ')}")
    response = (response or "").strip()[:300] or None
    if new_status == "declined" and (response is None or len(response) < 3):
        raise ValidationError("Please give a short reason so the driver knows why")
    handler = user["id"] if user["role"] != "driver" else None
    conn.execute(
        "UPDATE maintenance_requests SET status = ?, response = COALESCE(?, response), "
        "handler_id = COALESCE(?, handler_id), updated_at = ? WHERE id = ?",
        (new_status, response, handler, _now(), request_id))
    conn.commit()
    return get_request(conn, request_id)
