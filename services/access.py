"""Who may open which page. One table, so pages, menu and API all agree."""

PAGE_ROLES = {
    "dashboard": ("owner", "driver", "mechanic"),
    "vehicles": ("owner", "driver", "mechanic"),
    "fuel": ("owner", "driver"),
    "maintenance": ("owner", "driver", "mechanic"),
    "reports": ("owner",),
    "pipeline": ("owner",),
    "compare": ("owner",),
    "team": ("owner",),
}


def can_open(role, slug):
    return role in PAGE_ROLES.get(slug, ())


def driver_scope(user):
    """A driver only sees the vehicles assigned to them: return their user id. Others see all (None)."""
    return user["id"] if user and user["role"] == "driver" else None
