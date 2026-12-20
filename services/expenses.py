"""Everything one vehicle cost, in one list: fuel fill-ups and maintenance, with category filter, totals and paging."""
from exceptions import ValidationError
from models.maintenance import group_of, leaf_categories

_LEDGER = """
WITH ledger AS (
    SELECT 'fuel' AS source, id AS ref_id, log_date AS date, 'Fuel' AS category, total_cost AS amount,
           odometer_km, liters, price_per_liter, NULL AS description
    FROM fuel_logs WHERE vehicle_id = :vid
    UNION ALL
    SELECT 'maintenance', id, service_date, category, cost, odometer_km, NULL, NULL, description
    FROM maintenance_records WHERE vehicle_id = :vid
)
"""


def _where(allowed, category, start, end):
    """WHERE text with named placeholders only. `allowed` limits categories (None = all)."""
    clauses, params = [], {}
    if allowed is not None:
        names = sorted(allowed)
        keys = {f"a{i}": name for i, name in enumerate(names)}
        clauses.append("category IN (" + ", ".join(f":{k}" for k in keys) + ")" if keys else "0")
        params.update(keys)
    if category:
        clauses.append("category = :category")
        params["category"] = category
    if start:
        clauses.append("date >= :start")
        params["start"] = start
    if end:
        clauses.append("date < :end")
        params["end"] = end
    return ("WHERE " + " AND ".join(clauses)) if clauses else "", params


def _describe(row):
    if row["source"] == "fuel":
        return f"{row['liters']:g} L at \u20b1{row['price_per_liter']:.2f} per liter"
    return row["description"]


def vehicle_ledger(conn, vehicle_id, allowed=None, category=None, start=None, end=None, limit=10, offset=0):
    """Rows newest first, the sum for the filter, and a total per category (ignoring the category filter)."""
    if category and category not in leaf_categories():
        raise ValidationError("Category must be one of: " + ", ".join(sorted(leaf_categories())))
    where, params = _where(allowed, category, start, end)
    base = {"vid": vehicle_id}
    rows = conn.execute(
        _LEDGER + f"SELECT * FROM ledger {where} ORDER BY date DESC, source, ref_id DESC LIMIT :limit OFFSET :offset",
        {**base, **params, "limit": limit, "offset": offset}).fetchall()
    count, amount = conn.execute(
        _LEDGER + f"SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM ledger {where}", {**base, **params}).fetchone()
    cat_where, cat_params = _where(allowed, None, start, end)
    per_category = conn.execute(
        _LEDGER + f"SELECT category, COUNT(*) AS entries, SUM(amount) AS total FROM ledger {cat_where} "
        "GROUP BY category ORDER BY total DESC", {**base, **cat_params}).fetchall()
    return {
        "items": [{"source": r["source"], "id": r["ref_id"], "date": r["date"], "category": r["category"],
                   "group": group_of(r["category"]), "description": _describe(r),
                   "odometer_km": r["odometer_km"], "amount": round(r["amount"], 2)} for r in rows],
        "total": count,
        "amount": round(amount, 2),
        "by_category": [{"category": r["category"], "entries": r["entries"], "total": round(r["total"], 2)}
                        for r in per_category],
        "limit": limit,
        "offset": offset,
    }
