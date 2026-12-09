"""Database access. Every query uses ? placeholders, never string joining."""
import sqlite3

from exceptions import DuplicateError, NotFoundError, OdometerError, ValidationError


def _rows(cursor):
    return [dict(r) for r in cursor.fetchall()]


# ---------- users ----------
def count_users(conn):
    return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def create_user(conn, username, full_name, role, password_hash):
    try:
        cur = conn.execute(
            "INSERT INTO users (username, full_name, role, password_hash) VALUES (?, ?, ?, ?)",
            (username, full_name, role, password_hash),
        )
    except sqlite3.IntegrityError as exc:
        raise DuplicateError("That username is already taken") from exc
    conn.commit()
    return cur.lastrowid


def find_user(conn, username):
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    return dict(row) if row else None


def list_users(conn):
    return _rows(conn.execute("SELECT id, username, full_name, role FROM users ORDER BY role, username"))


def find_user_by_id(conn, user_id):
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


# ---------- vehicles ----------
def list_vehicles(conn, driver_id=None):
    return _rows(conn.execute(
        "SELECT * FROM vehicles WHERE (? IS NULL OR driver_id = ?) ORDER BY plate", (driver_id, driver_id)))


def get_vehicle(conn, vehicle_id):
    row = conn.execute("SELECT * FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if row is None:
        raise NotFoundError("Vehicle not found")
    return dict(row)


def _check_driver(conn, driver_id):
    if driver_id is None:
        return
    row = conn.execute("SELECT role FROM users WHERE id = ?", (driver_id,)).fetchone()
    if row is None or row["role"] != "driver":
        raise ValidationError("Driver must be an existing user with the driver role")


def insert_vehicle(conn, clean, owner_id=None):
    _check_driver(conn, clean["driver_id"])
    try:
        cur = conn.execute(
            "INSERT INTO vehicles (plate, kind, make_model, year, odometer_km, owner_id, driver_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (clean["plate"], clean["kind"], clean["make_model"], clean["year"],
             clean["odometer_km"], owner_id, clean["driver_id"]),
        )
    except sqlite3.IntegrityError as exc:
        raise DuplicateError("A vehicle with that plate number already exists") from exc
    conn.commit()
    return get_vehicle(conn, cur.lastrowid)


def update_vehicle(conn, vehicle_id, clean):
    get_vehicle(conn, vehicle_id)
    _check_driver(conn, clean["driver_id"])
    highest = conn.execute(
        "SELECT MAX(odometer_km) FROM fuel_logs WHERE vehicle_id = ?", (vehicle_id,)
    ).fetchone()[0]
    if highest is not None and clean["odometer_km"] < highest:
        raise OdometerError(f"Odometer cannot be lower than the latest fuel log ({highest} km)")
    try:
        conn.execute(
            "UPDATE vehicles SET plate = ?, kind = ?, make_model = ?, year = ?, odometer_km = ?, "
            "driver_id = ? WHERE id = ?",
            (clean["plate"], clean["kind"], clean["make_model"], clean["year"],
             clean["odometer_km"], clean["driver_id"], vehicle_id),
        )
    except sqlite3.IntegrityError as exc:
        raise DuplicateError("A vehicle with that plate number already exists") from exc
    conn.commit()
    return get_vehicle(conn, vehicle_id)


def delete_vehicle(conn, vehicle_id):
    get_vehicle(conn, vehicle_id)
    conn.execute("DELETE FROM vehicles WHERE id = ?", (vehicle_id,))
    conn.commit()


def find_vehicle_by_plate_key(conn, key):
    from models.vehicle import plate_key
    for row in conn.execute("SELECT * FROM vehicles"):
        if plate_key(row["plate"]) == key:
            return dict(row)
    return None


# ---------- fuel logs ----------
def get_fuel_log(conn, log_id):
    row = conn.execute(
        "SELECT f.*, v.plate FROM fuel_logs f JOIN vehicles v ON v.id = f.vehicle_id WHERE f.id = ?",
        (log_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError("Fuel log not found")
    return dict(row)


def list_fuel_logs(conn, vehicle_id=None, limit=100, offset=0, driver_id=None):
    cur = conn.execute(
        "SELECT f.*, v.plate FROM fuel_logs f JOIN vehicles v ON v.id = f.vehicle_id "
        "WHERE (? IS NULL OR f.vehicle_id = ?) AND (? IS NULL OR v.driver_id = ?) "
        "ORDER BY f.log_date DESC, f.odometer_km DESC LIMIT ? OFFSET ?",
        (vehicle_id, vehicle_id, driver_id, driver_id, limit, offset),
    )
    return _rows(cur)


def fuel_logs_grouped(conn):
    grouped = {}
    for row in conn.execute("SELECT * FROM fuel_logs ORDER BY vehicle_id, odometer_km"):
        grouped.setdefault(row["vehicle_id"], []).append(dict(row))
    return grouped


def check_odometer_sequence(conn, vehicle_id, log_date, odometer_km, exclude_id=None):
    """The reading must be above every earlier log and below every later log."""
    exclude = exclude_id if exclude_id is not None else -1
    before = conn.execute(
        "SELECT MAX(odometer_km) FROM fuel_logs WHERE vehicle_id = ? AND log_date <= ? AND id != ?",
        (vehicle_id, log_date, exclude),
    ).fetchone()[0]
    after = conn.execute(
        "SELECT MIN(odometer_km) FROM fuel_logs WHERE vehicle_id = ? AND log_date > ? AND id != ?",
        (vehicle_id, log_date, exclude),
    ).fetchone()[0]
    if before is not None and odometer_km <= before:
        raise OdometerError(f"Odometer must be higher than the earlier reading of {before} km")
    if after is not None and odometer_km >= after:
        raise OdometerError(f"Odometer must be lower than the later reading of {after} km")


def insert_fuel_log(conn, vehicle_id, clean, driver_id=None, commit=True):
    vehicle = get_vehicle(conn, vehicle_id)
    check_odometer_sequence(conn, vehicle_id, clean["log_date"], clean["odometer_km"])
    cur = conn.execute(
        "INSERT INTO fuel_logs (vehicle_id, log_date, odometer_km, liters, price_per_liter, "
        "total_cost, full_tank, driver_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (vehicle_id, clean["log_date"], clean["odometer_km"], clean["liters"],
         clean["price_per_liter"], clean["total_cost"], clean["full_tank"], driver_id),
    )
    if clean["odometer_km"] > vehicle["odometer_km"]:
        conn.execute("UPDATE vehicles SET odometer_km = ? WHERE id = ?", (clean["odometer_km"], vehicle_id))
    if commit:
        conn.commit()
    return get_fuel_log(conn, cur.lastrowid)


def update_fuel_log(conn, log_id, clean):
    existing = get_fuel_log(conn, log_id)
    check_odometer_sequence(conn, existing["vehicle_id"], clean["log_date"], clean["odometer_km"], log_id)
    conn.execute(
        "UPDATE fuel_logs SET log_date = ?, odometer_km = ?, liters = ?, price_per_liter = ?, "
        "total_cost = ?, full_tank = ? WHERE id = ?",
        (clean["log_date"], clean["odometer_km"], clean["liters"], clean["price_per_liter"],
         clean["total_cost"], clean["full_tank"], log_id),
    )
    conn.execute(
        "UPDATE vehicles SET odometer_km = MAX(odometer_km, ?) WHERE id = ?",
        (clean["odometer_km"], existing["vehicle_id"]),
    )
    conn.commit()
    return get_fuel_log(conn, log_id)


def delete_fuel_log(conn, log_id):
    get_fuel_log(conn, log_id)
    conn.execute("DELETE FROM fuel_logs WHERE id = ?", (log_id,))
    conn.commit()


# ---------- maintenance ----------
def list_tasks(conn, vehicle_id=None, driver_id=None):
    cur = conn.execute(
        "SELECT t.*, v.plate, v.odometer_km AS current_odometer, v.kind FROM maintenance_tasks t "
        "JOIN vehicles v ON v.id = t.vehicle_id WHERE (? IS NULL OR t.vehicle_id = ?) "
        "AND (? IS NULL OR v.driver_id = ?) ORDER BY v.plate, t.name",
        (vehicle_id, vehicle_id, driver_id, driver_id),
    )
    return _rows(cur)


def insert_task(conn, clean):
    get_vehicle(conn, clean["vehicle_id"])
    cur = conn.execute(
        "INSERT INTO maintenance_tasks (vehicle_id, name, category, interval_km, interval_days, "
        "last_done_km, last_done_date) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (clean["vehicle_id"], clean["name"], clean["category"], clean["interval_km"],
         clean["interval_days"], clean["last_done_km"], clean["last_done_date"]),
    )
    conn.commit()
    return _rows(conn.execute("SELECT * FROM maintenance_tasks WHERE id = ?", (cur.lastrowid,)))[0]


def list_records(conn, vehicle_id=None, limit=100, offset=0, driver_id=None):
    cur = conn.execute(
        "SELECT r.*, v.plate FROM maintenance_records r JOIN vehicles v ON v.id = r.vehicle_id "
        "WHERE (? IS NULL OR r.vehicle_id = ?) AND (? IS NULL OR v.driver_id = ?) "
        "ORDER BY r.service_date DESC, r.id DESC LIMIT ? OFFSET ?",
        (vehicle_id, vehicle_id, driver_id, driver_id, limit, offset),
    )
    return _rows(cur)


def insert_record(conn, clean, mechanic_id=None):
    vehicle = get_vehicle(conn, clean["vehicle_id"])
    if clean["task_id"] is not None:
        task = conn.execute(
            "SELECT * FROM maintenance_tasks WHERE id = ? AND vehicle_id = ?",
            (clean["task_id"], clean["vehicle_id"]),
        ).fetchone()
        if task is None:
            raise ValidationError("That task does not belong to this vehicle")
    cur = conn.execute(
        "INSERT INTO maintenance_records (vehicle_id, task_id, category, description, service_date, "
        "odometer_km, cost, mechanic_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (clean["vehicle_id"], clean["task_id"], clean["category"], clean["description"],
         clean["service_date"], clean["odometer_km"], clean["cost"], mechanic_id),
    )
    if clean["task_id"] is not None:
        conn.execute(
            "UPDATE maintenance_tasks SET last_done_km = ?, last_done_date = ? WHERE id = ?",
            (clean["odometer_km"], clean["service_date"], clean["task_id"]),
        )
    if clean["odometer_km"] > vehicle["odometer_km"]:
        conn.execute("UPDATE vehicles SET odometer_km = ? WHERE id = ?", (clean["odometer_km"], vehicle["id"]))
    conn.commit()
    return _rows(conn.execute(
        "SELECT r.*, v.plate FROM maintenance_records r JOIN vehicles v ON v.id = r.vehicle_id WHERE r.id = ?",
        (cur.lastrowid,)))[0]


def delete_record(conn, record_id):
    row = conn.execute("SELECT id FROM maintenance_records WHERE id = ?", (record_id,)).fetchone()
    if row is None:
        raise NotFoundError("Maintenance record not found")
    conn.execute("DELETE FROM maintenance_records WHERE id = ?", (record_id,))
    conn.commit()
