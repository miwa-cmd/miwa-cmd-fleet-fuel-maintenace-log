"""Seed realistic MADE-UP sample data. Run again any time: python -m scripts.seed --reset

Creates 20 owners, 20 drivers, 20 mechanics and 20 renters, 24 vehicles (most with a rental rate and a QR token),
~240 fuel logs, 72 maintenance tasks, 72 maintenance records, a few sample rentals (most paid, one with a down payment) and data/raw/fuel_import.csv
(a CSV with some deliberately bad rows so the pipeline has something to reject).
"""
import csv
import os
import random
import string
import sys
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

from db import connect, init_db, new_qr_token
from services import repo
from services.calculations import peso

FIRST = ["Juan", "Maria", "Jose", "Ana", "Pedro", "Rosa", "Mario", "Liza", "Ramon", "Grace",
         "Noel", "Joy", "Carlo", "Mica", "Ben", "Tess", "Dante", "Lani", "Rey", "Cora"]
LAST = ["Dela Cruz", "Santos", "Reyes", "Garcia", "Mendoza", "Bautista", "Ramos", "Aquino",
        "Cruz", "Villanueva", "Navarro", "Pascual", "Soriano", "Manalo", "Tolentino"]
JEEPNEY_MODELS = ["Toyota Hiace Modern Jeepney", "Isuzu Elf Modern Jeepney", "Hyundai H100 Jeepney",
                  "Mitsubishi L300 Jeepney"]
VAN_MODELS = ["Toyota Hiace Panel", "Suzuki Carry Van", "Nissan Urvan", "Mitsubishi L300 FB"]
BENCHMARK = {"jeepney": 6.0, "van": 9.0}
TASKS = [  # name, category, jeepney km, van km, days, cost range
    ("Oil change", "Oil", 3000, 5000, 180, (1800, 3200)),
    ("Brake inspection", "Brakes", 10000, 10000, 365, (900, 4500)),
    ("Tire rotation", "Tires", 8000, 8000, 240, (400, 900)),
]
CSV_FIELDS = ["plate", "date", "odometer_km", "liters", "price_per_liter", "full_tank"]


def reset_tables(conn):
    for table in ("pipeline_runs", "payments", "rentals", "maintenance_requests", "maintenance_records", "maintenance_tasks", "fuel_logs", "vehicles", "users"):
        conn.execute(f"DELETE FROM {table}")  # table names are fixed constants, not user input
    conn.commit()


def make_plate(rng, used):
    while True:
        plate = "".join(rng.choices(string.ascii_uppercase, k=3)) + " " + str(rng.randint(1000, 9999))
        if plate not in used:
            used.add(plate)
            return plate


def seed(conn, users_per_role=20, vehicle_count=24, today=None, rng_seed=17, csv_path=None):
    rng = random.Random(rng_seed)
    today = today or date.today()
    password = os.getenv("DEMO_PASSWORD", "demo12345")
    ids = {"owner": [], "driver": [], "mechanic": [], "renter": []}
    for role in ids:
        for n in range(1, users_per_role + 1):
            name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            ids[role].append(repo.create_user(conn, f"{role}{n:02d}", name, role,
                                              generate_password_hash(password)))

    used_plates = set()
    rentable = []
    csv_rows = []
    bad_plate = None
    for i in range(vehicle_count):
        kind = "jeepney" if i % 2 == 0 else "van"
        model = rng.choice(JEEPNEY_MODELS if kind == "jeepney" else VAN_MODELS)
        plate = make_plate(rng, used_plates)
        odo = rng.randint(20_000, 180_000)
        # every 6th vehicle is not for rent (rate 0); the others get a daily rental rate in pesos
        rate = 0 if i % 6 == 5 else rng.randrange(2500, 3600, 100) if kind == "jeepney" else rng.randrange(3000, 4600, 100)
        cur = conn.execute(
            "INSERT INTO vehicles (plate, kind, make_model, year, odometer_km, daily_rate, qr_token, owner_id, driver_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (plate, kind, model, rng.randint(2012, 2024), odo, rate, new_qr_token(),
             ids["owner"][i % len(ids["owner"])], ids["driver"][i % len(ids["driver"])]))
        vehicle_id = cur.lastrowid
        rentable.append((vehicle_id, rate))

        # 10 fuel logs, 12-16 days apart, ending 26-62 days ago
        log_date = today - timedelta(days=170)
        price = rng.uniform(56, 62)
        first_full = True
        for _ in range(10):
            distance = rng.randint(350, 700)
            kmpl = BENCHMARK[kind] * rng.uniform(0.75, 1.2)
            liters = round(distance / kmpl, 2)
            odo += distance
            log_date += timedelta(days=rng.randint(12, 16))
            price = round(price + rng.uniform(-0.6, 1.1), 2)
            full = 1 if first_full or rng.random() > 0.15 else 0
            first_full = False
            conn.execute(
                "INSERT INTO fuel_logs (vehicle_id, log_date, odometer_km, liters, price_per_liter, "
                "total_cost, full_tank, driver_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (vehicle_id, log_date.isoformat(), odo, liters, price, round(liters * price, 2), full,
                 ids["driver"][i % len(ids["driver"])]))
        conn.execute("UPDATE vehicles SET odometer_km = ? WHERE id = ?", (odo, vehicle_id))

        # 3 maintenance tasks with 1 past record each; some end up due or overdue
        for name, category, km_j, km_v, days, (low, high) in TASKS:
            interval_km = km_j if kind == "jeepney" else km_v
            last_km = max(0, odo - rng.randint(0, int(interval_km * 1.3)))
            last_date = today - timedelta(days=rng.randint(10, days + 60))
            cur_t = conn.execute(
                "INSERT INTO maintenance_tasks (vehicle_id, name, category, interval_km, interval_days, "
                "last_done_km, last_done_date) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (vehicle_id, name, category, interval_km, days, last_km, last_date.isoformat()))
            conn.execute(
                "INSERT INTO maintenance_records (vehicle_id, task_id, category, description, service_date, "
                "odometer_km, cost, mechanic_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (vehicle_id, cur_t.lastrowid, category, name, last_date.isoformat(), last_km,
                 peso(rng.uniform(low, high)), rng.choice(ids["mechanic"])))

        # import CSV: 5 new fill-ups for the first 5 vehicles
        if i < 5:
            row_date = today - timedelta(days=20)
            row_odo = odo
            for _ in range(5):
                distance = rng.randint(350, 650)
                liters = round(distance / (BENCHMARK[kind] * rng.uniform(0.85, 1.1)), 2)
                row_odo += distance
                row_date += timedelta(days=3)
                csv_rows.append({"plate": plate, "date": row_date.isoformat(), "odometer_km": row_odo,
                                 "liters": liters, "price_per_liter": round(rng.uniform(60, 64), 2),
                                 "full_tank": "yes"})
            if i == 0:
                bad_plate = (plate, odo, today)

    seed_requests(conn, today)
    seed_rentals(conn, rng, today, [v for v in rentable if v[1] > 0], ids["renter"])
    conn.commit()
    if csv_path:
        write_sample_csv(csv_path, csv_rows, bad_plate)
    return {"users": users_per_role * 4, "vehicles": vehicle_count}


def seed_requests(conn, today):
    """A few problems reported by drivers so the Requests tab has something to show."""
    mechanic = conn.execute("SELECT id FROM users WHERE role = 'mechanic' ORDER BY id LIMIT 1").fetchone()[0]
    rows = conn.execute("SELECT id, driver_id FROM vehicles WHERE driver_id IS NOT NULL ORDER BY id LIMIT 4").fetchall()
    plan = [("Brake pedal feels soft when stopping", "normal", "open", None),
            ("Engine gets hot on uphill roads", "urgent", "in_progress", "Checking the radiator on Friday"),
            ("Left headlight keeps flickering", "low", "done", "Replaced the bulb and cleaned the socket"),
            ("Strange noise from the rear wheels", "normal", "declined", "Normal for this model, nothing loose")]
    for (vehicle_id, driver_id), (text, urgency, status, reply) in zip(rows, plan):
        stamp = (today - timedelta(days=2)).isoformat() + "T08:00:00+00:00"
        conn.execute(
            "INSERT INTO maintenance_requests (vehicle_id, reporter_id, description, urgency, status, response, handler_id, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (vehicle_id, driver_id, text, urgency, status, reply, mechanic if reply else None, stamp, stamp))


def seed_rentals(conn, rng, today, vehicles, renter_ids):
    """One rental per vehicle (so confirmed dates never overlap): 3 done, 3 confirmed, 2 waiting for the owner."""
    plan = [("completed", -40), ("completed", -25), ("completed", -12),
            ("confirmed", -1), ("confirmed", 4), ("confirmed", 15), ("pending", 6), ("pending", 9)]
    for (vehicle_id, rate), (status, offset) in zip(vehicles, plan):
        days = rng.randint(1, 4)
        start = today + timedelta(days=offset)
        end = start + timedelta(days=days - 1)
        renter_id = renter_ids[rng.randrange(len(renter_ids))]
        name = conn.execute("SELECT full_name FROM users WHERE id = ?", (renter_id,)).fetchone()[0]
        rental_id = conn.execute(
            "INSERT INTO rentals (vehicle_id, renter_id, customer_name, start_date, end_date, days, daily_rate, "
            "total_price, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (vehicle_id, renter_id, name, start.isoformat(), end.isoformat(), days, rate, round(days * rate, 2),
             status, (start - timedelta(days=5)).isoformat() + "T08:00:00+00:00")).lastrowid
        if status in ("completed", "confirmed") and offset != 15:
            # most finished rentals are paid in full; the one starting in 4 days only has a 30% down payment; the far one is unpaid
            total = round(days * rate, 2)
            amount = round(total * 0.3, 2) if offset == 4 else total
            method = "cash" if offset == -25 else "gcash"
            channel = "cash" if method == "cash" else ("qr" if offset == -12 else "number")
            stamp = (start - timedelta(days=3)).isoformat() + "T09:00:00+00:00"
            conn.execute(
                "INSERT INTO payments (rental_id, user_id, method, amount, status, reference, mobile_last4, channel, created_at, paid_at) "
                "VALUES (?, ?, ?, ?, 'paid', ?, ?, ?, ?, ?)",
                (rental_id, renter_id, method, amount,
                 f"CASH-{rental_id:05d}" if method == "cash" else f"DEMO-{rng.randrange(16**8):08X}",
                 None if method == "cash" or channel == "qr" else f"{rng.randrange(10000):04d}".replace("0000", "1234"),
                 channel, stamp, stamp))


def write_sample_csv(path, good_rows, bad_info):
    """Good rows plus deliberately bad ones to show what the pipeline rejects."""
    plate, odo, today = bad_info
    rows = list(good_rows)
    rows[1] = {**rows[1], "date": date.fromisoformat(rows[1]["date"]).strftime("%m/%d/%Y")}  # other date format
    rows[2] = {**rows[2], "plate": rows[2]["plate"].lower().replace(" ", "-")}                # messy plate
    rows += [
        {"plate": plate, "date": today.isoformat(), "odometer_km": odo + 900, "liters": "", "price_per_liter": 60, "full_tank": "yes"},
        {"plate": plate, "date": today.isoformat(), "odometer_km": -50, "liters": 40, "price_per_liter": 60, "full_tank": "yes"},
        {"plate": plate, "date": today.isoformat(), "odometer_km": odo + 950, "liters": 40, "price_per_liter": "sixty", "full_tank": "yes"},
        {"plate": plate, "date": (today + timedelta(days=30)).isoformat(), "odometer_km": odo + 990, "liters": 40, "price_per_liter": 60, "full_tank": "yes"},
        {"plate": "ZZZ 0000", "date": today.isoformat(), "odometer_km": 12345, "liters": 30, "price_per_liter": 60, "full_tank": "yes"},
        dict(good_rows[3]),  # exact duplicate
        {"plate": plate, "date": today.isoformat(), "odometer_km": odo + 1000, "liters": 900, "price_per_liter": 60, "full_tank": "yes"},
    ]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    db_path = os.getenv("DATABASE_PATH", "fleet.db")
    init_db(db_path)
    conn = connect(db_path)
    try:
        if "--reset" in argv:
            reset_tables(conn)
        elif repo.count_users(conn) > 0:
            print("Database already has data. Use --reset to start over.")
            return 1
        info = seed(conn, csv_path=os.path.join("data", "raw", "fuel_import.csv"))
    finally:
        conn.close()
    print(f"Seeded {info['users']} users and {info['vehicles']} vehicles into {db_path}")
    print("Demo logins: owner01 / driver01 / mechanic01 / renter01, password from DEMO_PASSWORD (default demo12345)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
