"""Input validation. Every function raises ValidationError with a clear message."""
import re
from datetime import date, datetime, timedelta

from exceptions import ValidationError
from models.maintenance import leaf_categories, maintenance_categories
from models.vehicle import VEHICLE_CLASSES
from services.rentals import MAX_RENTAL_DAYS, rental_days

STAFF_ROLES = ("owner", "driver", "mechanic")
ROLES = STAFF_ROLES + ("renter",)
BOOK_AHEAD_DAYS = 365
DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d", "%d-%b-%Y")
PLATE_PARTS = re.compile(r"^([A-Z]{3})(\d{3,4})$")
USERNAME_PATTERN = re.compile(r"^[a-z0-9_]{3,30}$")


def get_number(data, key, label, low, high, integer=False, required=True):
    raw = data.get(key)
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        if required:
            raise ValidationError(f"{label} is required")
        return None
    if isinstance(raw, bool):
        raise ValidationError(f"{label} must be a number")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ValidationError(f"{label} must be a number") from None
    if value != value or not low <= value <= high:
        raise ValidationError(f"{label} must be between {low:g} and {high:g}")
    if integer:
        if value != int(value):
            raise ValidationError(f"{label} must be a whole number")
        return int(value)
    return value


def get_text(data, key, label, min_len=1, max_len=100, required=True):
    raw = data.get(key)
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        if required:
            raise ValidationError(f"{label} is required")
        return None
    if not isinstance(raw, str):
        raise ValidationError(f"{label} must be text")
    text = raw.strip()
    if not min_len <= len(text) <= max_len:
        raise ValidationError(f"{label} must be {min_len} to {max_len} characters")
    return text


def parse_date(text, label="Date", today=None, allow_future=False):
    if isinstance(text, date):
        parsed = text
    else:
        raw = str(text or "").strip()
        parsed = None
        for fmt in DATE_FORMATS:
            try:
                parsed = datetime.strptime(raw, fmt).date()
                break
            except ValueError:
                continue
        if parsed is None:
            raise ValidationError(f"{label} must look like 2026-12-31")
    today = today or date.today()
    if not allow_future and parsed > today:
        raise ValidationError(f"{label} cannot be in the future")
    if parsed.year < 2000:
        raise ValidationError(f"{label} is too old")
    return parsed


def parse_month(text):
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", text):
        raise ValidationError("Month must look like 2026-11")
    return text


def normalize_plate(raw):
    """'abc-1234', 'ABC1234' and ' abc  1234 ' all become 'ABC 1234'. Returns None if it is not a plate."""
    squeezed = re.sub(r"[^A-Za-z0-9]", "", str(raw)).upper()
    parts = PLATE_PARTS.match(squeezed)
    return f"{parts.group(1)} {parts.group(2)}" if parts else None


def validate_vehicle(data):
    """A blank plate is allowed: the system then assigns a temporary one (NEW 0001, NEW 0002 ...)."""
    plate = None
    if str(data.get("plate") or "").strip():
        plate = normalize_plate(get_text(data, "plate", "Plate number", 1, 20))
        if plate is None:
            raise ValidationError("Plate number must look like ABC 1234")
    kind = get_text(data, "kind", "Vehicle type", 1, 20).lower()
    if kind not in VEHICLE_CLASSES:
        raise ValidationError("Vehicle type must be jeepney or van")
    return {
        "plate": plate,
        "kind": kind,
        "make_model": get_text(data, "make_model", "Make and model", 2, 60),
        "year": get_number(data, "year", "Year", 1980, date.today().year + 1, integer=True),
        "odometer_km": get_number(data, "odometer_km", "Odometer", 0, 2_000_000, integer=True),
        "driver_id": get_number(data, "driver_id", "Driver", 1, 10**9, integer=True, required=False),
        # None = not given: new vehicles get 0 (not for rent), edits keep the current rate
        "daily_rate": get_number(data, "daily_rate", "Rental rate per day", 0, 100_000, required=False),
    }


def validate_fuel(data, today=None):
    liters = get_number(data, "liters", "Liters", 1, 300)
    price = get_number(data, "price_per_liter", "Price per liter", 20, 200)
    full = data.get("full_tank", True)
    if not isinstance(full, (bool, int)) or full not in (0, 1, True, False):
        raise ValidationError("Full tank must be true or false")
    return {
        "log_date": parse_date(data.get("log_date"), "Date", today).isoformat(),
        "odometer_km": get_number(data, "odometer_km", "Odometer", 0, 2_000_000, integer=True),
        "liters": liters,
        "price_per_liter": price,
        "total_cost": round(liters * price, 2),
        "full_tank": 1 if full else 0,
    }


def validate_task(data, today=None):
    interval_km = get_number(data, "interval_km", "Interval (km)", 100, 100_000, integer=True, required=False)
    interval_days = get_number(data, "interval_days", "Interval (days)", 7, 3650, integer=True, required=False)
    if interval_km is None and interval_days is None:
        raise ValidationError("Give an interval in km, in days, or both")
    category = get_text(data, "category", "Category", 1, 30)
    if category not in leaf_categories():
        raise ValidationError("Category must be one of: " + ", ".join(sorted(leaf_categories() - {"Fuel"})))
    if category == "Fuel":
        raise ValidationError("Fuel is not a maintenance category")
    last_date = data.get("last_done_date")
    return {
        "vehicle_id": get_number(data, "vehicle_id", "Vehicle", 1, 10**9, integer=True),
        "name": get_text(data, "name", "Task name", 2, 60),
        "category": category,
        "interval_km": interval_km,
        "interval_days": interval_days,
        "last_done_km": get_number(data, "last_done_km", "Last done (km)", 0, 2_000_000, integer=True, required=False),
        "last_done_date": parse_date(last_date, "Last done date", today).isoformat() if last_date not in (None, "") else None,
    }


def validate_record(data, today=None):
    category = get_text(data, "category", "Category", 1, 30)
    if category not in leaf_categories() or category == "Fuel":
        raise ValidationError("Category must be one of: " + ", ".join(maintenance_categories()))
    return {
        "vehicle_id": get_number(data, "vehicle_id", "Vehicle", 1, 10**9, integer=True),
        "task_id": get_number(data, "task_id", "Task", 1, 10**9, integer=True, required=False),
        "category": category,
        "description": get_text(data, "description", "Description", 2, 120),
        "service_date": parse_date(data.get("service_date"), "Service date", today).isoformat(),
        "odometer_km": get_number(data, "odometer_km", "Odometer", 0, 2_000_000, integer=True),
        "cost": get_number(data, "cost", "Cost", 0, 1_000_000),
    }


def validate_user(data):
    username = get_text(data, "username", "Username", 3, 30).lower()
    if not USERNAME_PATTERN.match(username):
        raise ValidationError("Username may only use letters, numbers and underscore")
    role = get_text(data, "role", "Role", 1, 20).lower()
    if role not in ROLES:
        raise ValidationError("Role must be owner, driver, mechanic or renter")
    password = data.get("password")
    if not isinstance(password, str) or len(password) < 8:
        raise ValidationError("Password must be at least 8 characters")
    if not (re.search(r"[A-Za-z]", password) and re.search(r"\d", password)):
        raise ValidationError("Password must contain a letter and a number")
    return {
        "username": username,
        "full_name": get_text(data, "full_name", "Full name", 2, 60),
        "role": role,
        "password": password,
    }


def validate_rental(data, today, staff=False):
    """Dates for a booking. Staff (the owner) also give the customer's name; renters book as themselves."""
    start = parse_date(data.get("start_date"), "Start date", today, allow_future=True)
    end = parse_date(data.get("end_date"), "End date", today, allow_future=True)
    if start < today:
        raise ValidationError("Start date cannot be in the past")
    if start > today + timedelta(days=BOOK_AHEAD_DAYS):
        raise ValidationError(f"Bookings open up to {BOOK_AHEAD_DAYS} days ahead")
    if end < start:
        raise ValidationError("End date must be on or after the start date")
    if rental_days(start, end) > MAX_RENTAL_DAYS:
        raise ValidationError(f"A single rental can be at most {MAX_RENTAL_DAYS} days")
    return {
        "vehicle_id": get_number(data, "vehicle_id", "Vehicle", 1, 10**9, integer=True),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "customer_name": get_text(data, "customer_name", "Customer name", 2, 60) if staff else None,
    }


def normalize_mobile(raw):
    """'0917 123 4567', '+63 917 123 4567' and '09171234567' all become '09171234567'. Raises if it is not a PH mobile number."""
    digits = re.sub(r"[\s\-()]", "", str(raw or ""))
    if digits.startswith("+63"):
        digits = "0" + digits[3:]
    if not re.fullmatch(r"09\d{9}", digits):
        raise ValidationError("Mobile number must look like 0917 123 4567")
    return digits


REQUEST_URGENCIES = ("low", "normal", "urgent")


def validate_request(data):
    """A driver's report that something is wrong with the vehicle."""
    urgency = str(data.get("urgency") or "normal").strip().lower()
    if urgency not in REQUEST_URGENCIES:
        raise ValidationError("Urgency must be low, normal or urgent")
    return {
        "vehicle_id": get_number(data, "vehicle_id", "Vehicle", 1, 10**9, integer=True),
        "description": get_text(data, "description", "Problem", 5, 300),
        "urgency": urgency,
    }


def validate_rates(data):
    """{'jeepney': 3000, 'van': 3500}: only the types given, each above zero."""
    rates = {}
    for kind in VEHICLE_CLASSES:
        value = get_number(data, kind, f"Rate for {kind}", 0, 100_000, required=False)
        if value:
            rates[kind] = round(value, 2)
    if not rates:
        raise ValidationError("Enter a rate above zero for at least one vehicle type")
    return rates
