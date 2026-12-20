"""Make vehicles available for rent on an existing database. Safe to run more than once.

    python -m scripts.make_rentable            give a rate to every vehicle that has none, and add 4 sample vehicles for rent
    python -m scripts.make_rentable --no-add   only give rates, do not add sample vehicles

Vehicles that already have a rate are never changed. The sample vehicles (RNT 1001 to RNT 1004) are added once.
Each one gets its own QR code, so print their stickers from the QR labels page.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from db import connect, init_db  # noqa: E402
from services import repo  # noqa: E402

DEFAULT_RATES = {"jeepney": 3000, "van": 3500}
SAMPLES = [
    ("RNT 1001", "jeepney", "Toyota Hiace Modern Jeepney", 2022, 3200, 18400),
    ("RNT 1002", "van", "Suzuki Carry Van", 2023, 3500, 9100),
    ("RNT 1003", "van", "Toyota Hiace Commuter", 2021, 4200, 41200),
    ("RNT 1004", "jeepney", "Mitsubishi L300 Jeepney", 2020, 2800, 66800),
]


def run(path, add_samples=True):
    init_db(path)  # also upgrades an older database
    conn = connect(path)
    try:
        rated = repo.set_missing_rates(conn, DEFAULT_RATES)
        added = []
        if add_samples:
            owner = conn.execute("SELECT id FROM users WHERE role = 'owner' ORDER BY id LIMIT 1").fetchone()
            for plate, kind, model, year, rate, odometer in SAMPLES:
                if conn.execute("SELECT 1 FROM vehicles WHERE plate = ?", (plate,)).fetchone():
                    continue
                repo.insert_vehicle(conn, {"plate": plate, "kind": kind, "make_model": model, "year": year,
                                           "odometer_km": odometer, "driver_id": None, "daily_rate": rate},
                                    owner_id=owner["id"] if owner else None)
                added.append(plate)
        rentable = conn.execute("SELECT COUNT(*) FROM vehicles WHERE daily_rate > 0").fetchone()[0]
        return {"rates_set": rated, "added": added, "rentable": rentable}
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description="Make vehicles available for rent.")
    parser.add_argument("--no-add", action="store_true", help="do not add the sample vehicles")
    args = parser.parse_args()
    path = os.getenv("DATABASE_PATH", "fleet.db")
    result = run(path, add_samples=not args.no_add)
    print(f"Database: {path}")
    print(f"Gave a rental rate to {result['rates_set']} vehicle(s) that had none.")
    print("Added sample vehicles: " + (", ".join(result["added"]) if result["added"] else "none (already there, or skipped)"))
    print(f"{result['rentable']} vehicle(s) can now be rented. Renters see them on the Rent a vehicle page.")


if __name__ == "__main__":
    main()
