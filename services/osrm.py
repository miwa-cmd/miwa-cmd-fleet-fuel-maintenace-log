"""External API: OSRM route distance (free, no key). Used to sanity-check trip distances."""
import os

import requests

from exceptions import ExternalServiceError, ValidationError

_CACHE = {}


def route_distance_km(lat1, lon1, lat2, lon2, timeout=5):
    for value, low, high, label in ((lat1, -90, 90, "Latitude"), (lat2, -90, 90, "Latitude"),
                                    (lon1, -180, 180, "Longitude"), (lon2, -180, 180, "Longitude")):
        if not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValidationError(f"{label} must be a number between {low} and {high}")
    key = (round(lat1, 4), round(lon1, 4), round(lat2, 4), round(lon2, 4))
    if key in _CACHE:
        return _CACHE[key]
    base = os.getenv("OSRM_BASE_URL", "https://router.project-osrm.org")
    url = f"{base}/route/v1/driving/{lon1},{lat1};{lon2},{lat2}?overview=false"
    try:
        res = requests.get(url, timeout=timeout, headers={"User-Agent": "fleet-log-student-project"})
        res.raise_for_status()
        data = res.json()
    except (requests.RequestException, ValueError) as exc:
        raise ExternalServiceError("Route service is unavailable. Please try again later.") from exc
    routes = data.get("routes") or []
    if data.get("code") != "Ok" or not routes:
        raise ExternalServiceError("No driving route found between those points")
    km = round(routes[0]["distance"] / 1000, 1)
    _CACHE[key] = km
    return km


def clear_cache():
    _CACHE.clear()
