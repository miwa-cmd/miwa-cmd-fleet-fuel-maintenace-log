"""Fuel efficiency and cost-per-km arithmetic (full-tank to full-tank method)."""
from exceptions import OdometerError, ValidationError


def peso(amount, digits=2):
    """Round money. 10 ** digits uses the exponent operator."""
    factor = 10 ** digits
    return round(amount * factor) / factor


def km_per_liter(distance_km, liters):
    if distance_km <= 0:
        raise ValidationError("Distance must be greater than zero")
    if liters <= 0:
        raise ValidationError("Liters must be greater than zero")
    return round(distance_km / liters, 2)


def cost_per_km(fuel_cost, distance_km):
    if distance_km <= 0:
        raise ValidationError("Distance must be greater than zero")
    return round(fuel_cost / distance_km, 2)


def next_service_milestone(odometer_km, interval_km):
    """Next multiple of interval_km above the odometer, e.g. 12,340 km / 5,000 -> 15,000."""
    return (odometer_km // interval_km + 1) * interval_km


def km_into_cycle(odometer_km, interval_km):
    """How far into the current service cycle the vehicle is (uses %)."""
    return odometer_km % interval_km


def compute_efficiency(entries):
    """Turn fuel log entries into efficiency segments.

    A segment runs from one full-tank fill to the next. Partial fills in between
    are added to the liters and cost of that segment. Entries need the keys
    odometer_km, liters, total_cost, full_tank and log_date.
    """
    ordered = sorted(entries, key=lambda e: e["odometer_km"])
    segments = []
    last_full = None
    liters_acc = 0.0
    cost_acc = 0.0
    for entry in ordered:
        if last_full is None:
            if entry["full_tank"]:
                last_full = entry
            continue
        liters_acc += entry["liters"]
        cost_acc += entry["total_cost"]
        if not entry["full_tank"]:
            continue
        distance = entry["odometer_km"] - last_full["odometer_km"]
        if distance <= 0:
            raise OdometerError("Odometer readings must increase between fill-ups")
        segments.append({
            "date": entry["log_date"],
            "odometer_km": entry["odometer_km"],
            "distance_km": distance,
            "liters": round(liters_acc, 2),
            "fuel_cost": round(cost_acc, 2),
            "km_per_liter": km_per_liter(distance, liters_acc),
            "cost_per_km": cost_per_km(cost_acc, distance),
        })
        last_full = entry
        liters_acc = 0.0
        cost_acc = 0.0
    return segments


def summarize(segments):
    """Weighted totals over many segments (not an average of averages)."""
    km = sum(s["distance_km"] for s in segments)
    liters = sum(s["liters"] for s in segments)
    cost = sum(s["fuel_cost"] for s in segments)
    if km <= 0 or liters <= 0:
        return {"total_km": 0, "total_liters": 0.0, "fuel_cost": 0.0,
                "avg_km_per_liter": None, "avg_cost_per_km": None}
    return {
        "total_km": km,
        "total_liters": round(liters, 2),
        "fuel_cost": round(cost, 2),
        "avg_km_per_liter": km_per_liter(km, liters),
        "avg_cost_per_km": cost_per_km(cost, km),
    }
