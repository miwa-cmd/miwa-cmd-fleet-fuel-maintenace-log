"""Maintenance schedule model and the expense category tree (recursion)."""
from datetime import date, timedelta

# Expense categories as a tree. Leaves are the categories users can pick.
CATEGORY_TREE = {
    "Fuel": {},
    "Maintenance": {
        "Engine": {"Oil": {}, "Filters": {}, "Battery": {}},
        "Brakes": {},
        "Tires": {},
        "Repairs": {},
        "Other": {},
    },
}


def leaf_categories(tree=CATEGORY_TREE):
    """Recursively collect leaf names. Base case: a node with no children is a leaf."""
    leaves = set()
    for name, children in tree.items():
        if not children:
            leaves.add(name)
        else:
            leaves |= leaf_categories(children)
    return leaves


def ordered_leaves(tree=CATEGORY_TREE):
    """Leaf names in the order they appear in the tree (used to fill dropdowns). Recursive like leaf_categories."""
    names = []
    for name, children in tree.items():
        names.extend(ordered_leaves(children) if children else [name])
    return names


def maintenance_categories():
    """The categories a mechanic can pick when logging a service (everything under Maintenance)."""
    return ordered_leaves(CATEGORY_TREE["Maintenance"])


def group_of(category, tree=CATEGORY_TREE):
    """Top-level group of a leaf category: 'Fuel' for Fuel, 'Maintenance' for Oil, Brakes, Tires and so on."""
    for group, children in tree.items():
        if category == group or category in leaf_categories(children):
            return group
    return None


def rollup(name, children, leaf_costs):
    """Recursively total the cost of a category and all its sub-categories.

    Base case: no children -> the node's own cost from leaf_costs.
    """
    if not children:
        return {"name": name, "total": round(leaf_costs.get(name, 0.0), 2), "children": []}
    kids = [rollup(child, sub, leaf_costs) for child, sub in children.items()]
    return {
        "name": name,
        "total": round(sum(k["total"] for k in kids), 2),
        "children": kids,
    }


class MaintenanceTask:
    """A recurring job (oil change, brake check) due by mileage, by date, or both."""

    SOON_KM = 500
    SOON_DAYS = 14

    def __init__(self, name, category, interval_km=None, interval_days=None,
                 last_done_km=None, last_done_date=None, task_id=None):
        self.id = task_id
        self.name = name
        self.category = category
        self.interval_km = interval_km
        self.interval_days = interval_days
        self.last_done_km = last_done_km
        self.last_done_date = last_done_date

    def next_due_km(self, current_odometer):
        if self.interval_km is None:
            return None
        if self.last_done_km is None:
            # never serviced: use the next mileage milestone (5,000, 10,000, ...)
            return (current_odometer // self.interval_km + 1) * self.interval_km
        return self.last_done_km + self.interval_km

    def next_due_date(self):
        if self.interval_days is None or self.last_done_date is None:
            return None
        return date.fromisoformat(self.last_done_date) + timedelta(days=self.interval_days)

    def status(self, current_odometer, today=None):
        today = today or date.today()
        due_km = self.next_due_km(current_odometer)
        due_date = self.next_due_date()
        remaining_km = None if due_km is None else due_km - current_odometer
        days_left = None if due_date is None else (due_date - today).days

        km_overdue = remaining_km is not None and remaining_km <= 0
        date_overdue = days_left is not None and days_left < 0
        km_soon = remaining_km is not None and remaining_km <= self.SOON_KM
        date_soon = days_left is not None and days_left <= self.SOON_DAYS

        if km_overdue or date_overdue:
            state = "overdue"
        elif km_soon or date_soon:
            state = "due_soon"
        else:
            state = "ok"

        if km_overdue or km_soon:
            reason = "mileage"
        elif date_overdue or date_soon:
            reason = "date"
        else:
            reason = None
        return {
            "state": state,
            "reason": reason,
            "due_km": due_km,
            "due_date": due_date.isoformat() if due_date else None,
            "remaining_km": remaining_km,
            "days_left": days_left,
        }
