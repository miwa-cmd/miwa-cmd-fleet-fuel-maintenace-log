"""One call that answers 'what needs my attention?' for the signed-in person.

It feeds the dashboard to-do list and the counts next to menu items, so each role is told only what it can act on.
"""
from services import access, issues, rentals, reports

_UNPAID = ("r.status IN ('confirmed', 'completed') AND r.total_price - COALESCE("
           "(SELECT SUM(p.amount) FROM payments p WHERE p.rental_id = r.id AND p.status = 'paid'), 0) > 0.005")


def _sum(conn, sql, *params):
    return round(conn.execute(sql, params).fetchone()[0] or 0, 2)


def build(conn, user, today):
    role = user["role"]
    if role == "renter":
        return {
            "role": role,
            "to_pay": conn.execute(f"SELECT COUNT(*) FROM rentals r WHERE r.renter_id = ? AND {_UNPAID}", (user["id"],)).fetchone()[0],
            "waiting": rentals.count_rentals(conn, user["id"], "pending"),
        }
    scope = access.vehicle_scope(conn, user)
    alerts = [a for a in reports.maintenance_alerts(conn, today, "attention") if scope is None or a["vehicle_id"] in scope]
    overdue = sum(1 for a in alerts if a["state"] == "overdue")
    result = {
        "role": role,
        "overdue_jobs": overdue,
        "due_soon_jobs": len(alerts) - overdue,
        "open_requests": issues.count_requests(conn, scope, "open"),
        "urgent_requests": issues.count_requests(conn, scope, "open", urgency="urgent"),
    }
    if role == "owner":
        month = today.strftime("%Y-%m")
        start, end = reports.month_range(month)
        fuel = _sum(conn, "SELECT SUM(total_cost) FROM fuel_logs WHERE log_date >= ? AND log_date < ?", start, end)
        service = _sum(conn, "SELECT SUM(cost) FROM maintenance_records WHERE service_date >= ? AND service_date < ?", start, end)
        collected = _sum(conn, "SELECT SUM(amount) FROM payments WHERE status = 'paid' AND substr(paid_at, 1, 10) >= ? "
                               "AND substr(paid_at, 1, 10) < ?", start, end)
        result.update(
            pending_rentals=rentals.count_rentals(conn, None, "pending"),
            unpaid_rentals=conn.execute(f"SELECT COUNT(*) FROM rentals r WHERE {_UNPAID}").fetchone()[0],
            month=month, spent_month=round(fuel + service, 2), collected_month=collected)
    return result
