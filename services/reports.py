"""Fleet overview, maintenance alerts, monthly expense report and chart."""
import io
from datetime import date

import matplotlib

matplotlib.use("Agg")  # no display needed on the server
import matplotlib.pyplot as plt  # noqa: E402

from models.maintenance import CATEGORY_TREE, MaintenanceTask, rollup  # noqa: E402
from models.vehicle import vehicle_from_row  # noqa: E402
from services import repo  # noqa: E402
from services.calculations import compute_efficiency, cost_per_km, km_per_liter, summarize  # noqa: E402

STATE_RANK = {"overdue": 0, "due_soon": 1, "ok": 2}


def fleet_overview(conn):
    grouped = repo.fuel_logs_grouped(conn)
    overview = []
    for row in repo.list_vehicles(conn):
        vehicle = vehicle_from_row(row)
        summary = summarize(compute_efficiency(grouped.get(row["id"], [])))
        item = dict(row)
        item.update(summary)
        item["kind_label"] = vehicle.LABEL
        item["benchmark_kmpl"] = vehicle.BENCHMARK_KMPL
        item["rating"] = (vehicle.efficiency_rating(summary["avg_km_per_liter"])
                          if summary["avg_km_per_liter"] else None)
        overview.append(item)
    return overview


def vehicle_efficiency(conn, vehicle_id):
    row = repo.get_vehicle(conn, vehicle_id)
    logs = repo.fuel_logs_grouped(conn).get(vehicle_id, [])
    segments = compute_efficiency(logs)
    summary = summarize(segments)
    vehicle = vehicle_from_row(row)
    return {
        "vehicle": row["plate"],
        "benchmark_kmpl": vehicle.BENCHMARK_KMPL,
        "rating": vehicle.efficiency_rating(summary["avg_km_per_liter"]) if summary["avg_km_per_liter"] else None,
        "summary": summary,
        "segments": segments,
    }


def maintenance_alerts(conn, today=None, state=None):
    today = today or date.today()
    alerts = []
    for row in repo.list_tasks(conn):
        task = MaintenanceTask(row["name"], row["category"], row["interval_km"], row["interval_days"],
                               row["last_done_km"], row["last_done_date"], row["id"])
        status = task.status(row["current_odometer"], today)
        if state == "attention" and status["state"] == "ok":
            continue
        if state in ("overdue", "due_soon", "ok") and status["state"] != state:
            continue
        vehicle = vehicle_from_row({"kind": row["kind"], "plate": row["plate"], "make_model": "",
                                    "year": 0, "odometer_km": row["current_odometer"], "id": row["vehicle_id"]})
        remaining = status["remaining_km"]
        status["est_days_to_due"] = vehicle.days_to_cover(max(remaining, 0)) if remaining is not None else None
        alerts.append({"task_id": row["id"], "vehicle_id": row["vehicle_id"], "plate": row["plate"],
                       "task": row["name"], "category": row["category"],
                       "current_odometer": row["current_odometer"], **status})
    alerts.sort(key=lambda a: (STATE_RANK[a["state"]],
                               a["remaining_km"] if a["remaining_km"] is not None else 10**9))
    return alerts


def month_range(month):
    year, mon = int(month[:4]), int(month[5:7])
    start = date(year, mon, 1)
    end = date(year + mon // 12, mon % 12 + 1, 1)
    return start.isoformat(), end.isoformat()


def monthly_report(conn, month):
    start, end = month_range(month)
    plates = {v["id"]: v["plate"] for v in repo.list_vehicles(conn)}
    fuel = {r["vehicle_id"]: (r["liters"], r["cost"]) for r in conn.execute(
        "SELECT vehicle_id, SUM(liters) AS liters, SUM(total_cost) AS cost FROM fuel_logs "
        "WHERE log_date >= ? AND log_date < ? GROUP BY vehicle_id", (start, end))}
    maint = {r["vehicle_id"]: r["cost"] for r in conn.execute(
        "SELECT vehicle_id, SUM(cost) AS cost FROM maintenance_records "
        "WHERE service_date >= ? AND service_date < ? GROUP BY vehicle_id", (start, end))}
    by_category = {r["category"]: r["cost"] for r in conn.execute(
        "SELECT category, SUM(cost) AS cost FROM maintenance_records "
        "WHERE service_date >= ? AND service_date < ? GROUP BY category", (start, end))}
    grouped = repo.fuel_logs_grouped(conn)

    rows = []
    for vehicle_id, plate in plates.items():
        month_segments = [s for s in compute_efficiency(grouped.get(vehicle_id, []))
                          if start <= s["date"] < end]
        seg = summarize(month_segments)
        fuel_liters, fuel_cost = fuel.get(vehicle_id, (0.0, 0.0))
        maintenance_cost = maint.get(vehicle_id, 0.0)
        total = fuel_cost + maintenance_cost
        if total == 0 and seg["total_km"] == 0:
            continue
        rows.append({
            "vehicle_id": vehicle_id, "plate": plate,
            "liters": round(fuel_liters, 2), "fuel_cost": round(fuel_cost, 2),
            "maintenance_cost": round(maintenance_cost, 2), "total_cost": round(total, 2),
            "km": seg["total_km"],
            "km_per_liter": seg["avg_km_per_liter"], "cost_per_km": seg["avg_cost_per_km"],
        })
    rows.sort(key=lambda r: r["total_cost"], reverse=True)

    fuel_total = round(sum(r["fuel_cost"] for r in rows), 2)
    maint_total = round(sum(r["maintenance_cost"] for r in rows), 2)
    km_total = sum(r["km"] for r in rows)
    seg_liters = sum(r["km"] / r["km_per_liter"] for r in rows if r["km_per_liter"])
    seg_cost = sum(r["km"] * r["cost_per_km"] for r in rows if r["cost_per_km"])
    leaf_costs = {"Fuel": fuel_total, **by_category}
    return {
        "month": month,
        "totals": {
            "fuel_cost": fuel_total, "maintenance_cost": maint_total,
            "total_cost": round(fuel_total + maint_total, 2), "km": km_total,
            "km_per_liter": km_per_liter(km_total, seg_liters) if km_total and seg_liters else None,
            "fuel_cost_per_km": cost_per_km(seg_cost, km_total) if km_total else None,
            "all_in_cost_per_km": cost_per_km(fuel_total + maint_total, km_total) if km_total else None,
        },
        "vehicles": rows,
        "categories": rollup("All expenses", CATEGORY_TREE, leaf_costs),
    }


def render_chart(report):
    """Stacked horizontal bars: fuel + maintenance per vehicle (top 10). Returns PNG bytes."""
    rows = report["vehicles"][:10][::-1]
    fig, ax = plt.subplots(figsize=(7, max(2.5, 0.45 * len(rows) + 1.2)))
    if rows:
        plates = [r["plate"] for r in rows]
        fuel = [r["fuel_cost"] for r in rows]
        maint = [r["maintenance_cost"] for r in rows]
        ax.barh(plates, fuel, label="Fuel", color="#2563eb")
        ax.barh(plates, maint, left=fuel, label="Maintenance", color="#f59e0b")
        ax.legend(loc="lower right")
    else:
        ax.text(0.5, 0.5, "No expenses recorded this month", ha="center", va="center")
        ax.set_axis_off()
    ax.set_xlabel("Pesos")
    ax.set_title(f"Expenses per vehicle, {report['month']}")
    fig.tight_layout()
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=110)
    plt.close(fig)
    return buffer.getvalue()
