"""Who may see and do what. Pages, API and tests all use these rules, so a role cannot see more in one place than another."""
from exceptions import PermissionDenied
from models.maintenance import leaf_categories
from services import repo

HIDDEN_FROM_MECHANIC = ("fuel_cost", "avg_cost_per_km")  # mechanics see km/L but no fuel money


def vehicle_scope(conn, user):
    """None = every vehicle. Otherwise the list of vehicle ids this person may work with."""
    role = user["role"]
    if role == "driver":
        return repo.driver_vehicle_ids(conn, user["id"])
    if role in ("owner", "mechanic"):
        return None
    return []  # renters never see fleet data, only the rental pages


def require_vehicle(conn, user, vehicle_id):
    scope = vehicle_scope(conn, user)
    if scope is not None and vehicle_id not in scope:
        raise PermissionDenied("That vehicle is not assigned to you")


def expense_categories(role):
    """Which expense categories a role may see. None = all. Drivers see fuel, mechanics see maintenance."""
    if role == "owner":
        return None
    if role == "driver":
        return {"Fuel"}
    if role == "mechanic":
        return leaf_categories() - {"Fuel"}
    return set()


def vehicle_caps(user, vehicle):
    """What this viewer can do on one vehicle's QR page. `user` is None for someone who just scanned the code."""
    role = user["role"] if user else None
    assigned = bool(user) and vehicle["driver_id"] == user["id"]
    return {
        "expenses": role in ("owner", "mechanic") or (role == "driver" and assigned),
        "fuel": role == "owner" or (role == "driver" and assigned),
        "service": role in ("owner", "mechanic"),
        "book": role == "renter" and vehicle["daily_rate"] > 0,
        "income": role == "owner",
    }


def present_vehicle(item, role):
    """Remove fields the role should not see from a vehicle dict."""
    item = dict(item)
    if role == "mechanic":
        for key in HIDDEN_FROM_MECHANIC:
            item.pop(key, None)
    return item
