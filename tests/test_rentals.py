"""Rental pricing, availability, booking life cycle and the database upgrade for older fleet.db files."""
import os
import sqlite3
import tempfile
import unittest
from datetime import date

from db import connect, init_db
from services.rentals import quote, rental_days
from tests.test_api import ApiTestCase


class RentalCase(ApiTestCase):
    def vehicle(self):
        self.as_user("owner01")
        return self.client.get("/api/vehicles").get_json()[0]

    def book(self, vehicle, start="2027-02-10", end="2027-02-12", user="renter01"):
        self.as_user(user)
        return self.client.post("/api/rentals", json={"vehicle_id": vehicle["id"], "start_date": start, "end_date": end})

    def move(self, rental_id, status, user="owner01"):
        self.as_user(user)
        return self.client.patch(f"/api/rentals/{rental_id}", json={"status": status})


class TestPricing(unittest.TestCase):
    def test_first_and_last_day_both_count(self):
        self.assertEqual(rental_days(date(2027, 2, 10), date(2027, 2, 12)), 3)
        self.assertEqual(rental_days(date(2027, 2, 10), date(2027, 2, 10)), 1)
        self.assertEqual(quote(3200, date(2027, 2, 10), date(2027, 2, 12))["total"], 9600)


class TestBooking(RentalCase):
    def test_quote_shows_total_and_availability(self):
        v = self.vehicle()
        self.as_user("renter01")
        q = self.client.get(f"/api/rentals/quote?vehicle_id={v['id']}&start_date=2027-02-10&end_date=2027-02-12").get_json()
        self.assertEqual((q["days"], q["total"], q["available"]), (3, round(3 * v["daily_rate"], 2), True))

    def test_renter_request_is_pending_in_their_name(self):
        v = self.vehicle()
        res = self.book(v)
        self.assertEqual(res.status_code, 201)
        r = res.get_json()
        self.assertEqual((r["status"], r["days"], r["plate"]), ("pending", 3, v["plate"]))
        self.assertEqual(r["total_price"], round(3 * v["daily_rate"], 2))
        self.assertEqual(r["customer_name"], self.client.get("/api/me").get_json()["full_name"])

    def test_price_is_frozen_when_booked(self):
        v = self.vehicle()
        rental = self.book(v).get_json()
        self.as_user("owner01")
        body = {k: v[k] for k in ("plate", "kind", "make_model", "year", "odometer_km")}
        self.client.put(f"/api/vehicles/{v['id']}", json={**body, "daily_rate": 9999})
        again = self.client.get("/api/rentals?limit=50").get_json()
        self.assertEqual(next(r for r in again if r["id"] == rental["id"])["total_price"], rental["total_price"])

    def test_invalid_dates_are_400(self):
        v = self.vehicle()
        for start, end in (("2026-12-01", "2026-12-03"), ("2027-02-12", "2027-02-10"), ("2027-02-01", "2027-04-01"),
                           ("2029-01-01", "2029-01-02"), ("soon", "later")):
            self.assertEqual(self.book(v, start, end).status_code, 400, (start, end))

    def test_vehicle_without_rate_cannot_be_booked(self):
        v = self.vehicle()
        body = {k: v[k] for k in ("plate", "kind", "make_model", "year", "odometer_km")}
        self.client.put(f"/api/vehicles/{v['id']}", json={**body, "daily_rate": 0})
        self.assertEqual(self.book(v).status_code, 400)
        self.as_user("renter01")
        self.assertNotIn(v["id"], [x["id"] for x in self.client.get("/api/rentable-vehicles?limit=50").get_json()])

    def test_owner_walk_in_is_confirmed_and_needs_a_name(self):
        v = self.vehicle()
        body = {"vehicle_id": v["id"], "start_date": "2027-03-01", "end_date": "2027-03-02"}
        self.assertEqual(self.client.post("/api/rentals", json=body).status_code, 400)
        res = self.client.post("/api/rentals", json={**body, "customer_name": "Aling Nena"})
        self.assertEqual((res.status_code, res.get_json()["status"]), (201, "confirmed"))

    def test_other_roles_cannot_book(self):
        v = self.vehicle()
        for user in ("driver01", "mechanic01"):
            self.assertEqual(self.book(v, user=user).status_code, 403, user)


class TestAvailability(RentalCase):
    def test_confirmed_dates_block_new_requests(self):
        v = self.vehicle()
        first = self.book(v).get_json()
        self.assertEqual(self.move(first["id"], "confirmed").status_code, 200)
        clash = self.book(v, "2027-02-12", "2027-02-14", user="renter02")  # shares the last day
        self.assertEqual(clash.status_code, 409)
        self.assertIn("2027-02-10", clash.get_json()["error"])
        self.assertEqual(self.book(v, "2027-02-13", "2027-02-14", user="renter02").status_code, 201)

    def test_pending_requests_do_not_block_each_other_but_only_one_can_be_confirmed(self):
        v = self.vehicle()
        a = self.book(v, user="renter01").get_json()
        b = self.book(v, user="renter02").get_json()
        self.assertEqual(self.move(a["id"], "confirmed").status_code, 200)
        self.assertEqual(self.move(b["id"], "confirmed").status_code, 409)
        self.assertEqual(self.move(b["id"], "rejected").status_code, 200)

    def test_quote_and_sheet_show_booked_dates(self):
        v = self.vehicle()
        self.move(self.book(v).get_json()["id"], "confirmed")
        self.as_user("renter02")
        q = self.client.get(f"/api/rentals/quote?vehicle_id={v['id']}&start_date=2027-02-11&end_date=2027-02-11").get_json()
        self.assertFalse(q["available"])
        html = self.app.test_client().get(f"/q/{v['qr_token']}").get_data(as_text=True)
        self.assertIn("2027-02-10 to 2027-02-12", html)


class TestStatusRules(RentalCase):
    def test_renter_can_cancel_own_pending_only(self):
        v = self.vehicle()
        mine = self.book(v).get_json()
        self.assertEqual(self.move(mine["id"], "confirmed", "renter01").status_code, 409)  # cannot approve own request
        self.assertEqual(self.move(mine["id"], "cancelled", "renter02").status_code, 403)  # not their booking
        self.assertEqual(self.move(mine["id"], "cancelled", "renter01").get_json()["status"], "cancelled")
        self.assertEqual(self.move(mine["id"], "pending", "owner01").status_code, 409)  # cancelled is final

    def test_unknown_status_is_400_and_driver_is_refused(self):
        r = self.book(self.vehicle()).get_json()
        self.assertEqual(self.move(r["id"], "banana").status_code, 400)
        self.assertEqual(self.move(r["id"], "confirmed", "driver01").status_code, 403)

    def test_cannot_complete_before_start_but_can_when_started(self):
        v = self.vehicle()
        rental = self.book(v).get_json()
        self.move(rental["id"], "confirmed")
        self.assertEqual(self.move(rental["id"], "completed").status_code, 400)
        conn = connect(self.app.config["DATABASE"])  # pretend the rental already began
        conn.execute("UPDATE rentals SET start_date = '2026-12-01' WHERE id = ?", (rental["id"],))
        conn.commit()
        conn.close()
        self.client.post(f"/api/rentals/{rental['id']}/payments", json={"method": "cash"})  # owner records the full payment
        self.assertEqual(self.move(rental["id"], "completed").get_json()["status"], "completed")

    def test_cannot_complete_until_fully_paid_but_part_payments_are_fine(self):
        rental = self.book(self.vehicle()).get_json()
        self.move(rental["id"], "confirmed")
        conn = connect(self.app.config["DATABASE"])  # pretend the rental already began
        conn.execute("UPDATE rentals SET start_date = '2026-12-01' WHERE id = ?", (rental["id"],))
        conn.commit()
        conn.close()
        self.assertEqual(self.move(rental["id"], "completed").status_code, 409)  # nothing paid
        self.client.post(f"/api/rentals/{rental['id']}/payments", json={"method": "cash", "amount": 300})
        res = self.move(rental["id"], "completed")
        self.assertEqual(res.status_code, 409)  # part payment only: still owes the rest
        self.assertIn("balance", res.get_json()["error"])
        self.client.post(f"/api/rentals/{rental['id']}/payments", json={"method": "cash"})  # the rest
        self.assertEqual(self.move(rental["id"], "completed").get_json()["status"], "completed")

    def test_lists_are_scoped_filtered_and_paged(self):
        v = self.vehicle()
        a = self.book(v, user="renter01").get_json()
        b = self.book(v, "2027-05-01", "2027-05-02", user="renter02").get_json()
        self.as_user("renter01")
        me = self.client.get("/api/me").get_json()["id"]
        mine = self.client.get("/api/rentals?limit=100").get_json()
        self.assertIn(a["id"], [r["id"] for r in mine])
        self.assertNotIn(b["id"], [r["id"] for r in mine])
        self.assertTrue(all(r["renter_id"] == me for r in mine))
        self.as_user("owner01")
        pending = self.client.get("/api/rentals?status=pending&limit=1")
        self.assertEqual(len(pending.get_json()), 1)
        self.assertGreaterEqual(int(pending.headers["X-Total-Count"]), 2)
        self.assertEqual(self.client.get("/api/rentals?status=bogus").status_code, 400)

    def test_income_shows_for_owner_only(self):
        v = self.vehicle()
        html = self.client.get(f"/q/{v['qr_token']}").get_data(as_text=True)
        self.assertIn("Rental income", html)
        self.assertIn("confirmed or completed booking", html)


class TestDatabaseUpgrade(unittest.TestCase):
    """A fleet.db made before QR codes and rentals must keep its data and gain the new columns."""

    OLD_SCHEMA = """
    CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, full_name TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('owner', 'driver', 'mechanic')), password_hash TEXT NOT NULL);
    CREATE TABLE vehicles (id INTEGER PRIMARY KEY AUTOINCREMENT, plate TEXT NOT NULL UNIQUE,
        kind TEXT NOT NULL CHECK (kind IN ('jeepney', 'van')), make_model TEXT NOT NULL, year INTEGER NOT NULL,
        odometer_km INTEGER NOT NULL DEFAULT 0, owner_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
        driver_id INTEGER REFERENCES users(id) ON DELETE SET NULL);
    INSERT INTO users VALUES (1, 'owner01', 'Olive Owner', 'owner', 'x'), (2, 'driver01', 'Dan Driver', 'driver', 'x');
    INSERT INTO vehicles VALUES (1, 'AAA 1111', 'van', 'Old Van', 2015, 1000, 1, 2), (2, 'BBB 2222', 'jeepney', 'Old Jeep', 2012, 5000, 1, 2);
    """

    def test_upgrade_keeps_data_and_adds_features(self):
        path = os.path.join(tempfile.mkdtemp(), "old.db")
        raw = sqlite3.connect(path)
        raw.executescript(self.OLD_SCHEMA)
        raw.commit()
        raw.close()
        init_db(path)
        init_db(path)  # running it again changes nothing
        conn = connect(path)
        try:
            tokens = [r[0] for r in conn.execute("SELECT qr_token FROM vehicles")]
            self.assertTrue(all(tokens) and len(set(tokens)) == 2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT driver_id FROM vehicles WHERE id = 1").fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT daily_rate FROM vehicles WHERE id = 1").fetchone()[0], 0)
            conn.execute("INSERT INTO users (username, full_name, role, password_hash) VALUES ('r', 'R', 'renter', 'x')")
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            conn.close()


class TestMakeRentable(unittest.TestCase):
    def test_gives_rates_adds_samples_and_can_be_repeated(self):
        from scripts.make_rentable import SAMPLES, run
        from scripts.seed import seed
        path = os.path.join(tempfile.mkdtemp(), "fleet.db")
        init_db(path)
        conn = connect(path)
        seed(conn, users_per_role=2, vehicle_count=6, csv_path=None)
        conn.execute("UPDATE vehicles SET daily_rate = 0")  # like an older database where nothing could be rented yet
        conn.execute("UPDATE vehicles SET daily_rate = 2222 WHERE id = 1")
        conn.commit()
        conn.close()
        first = run(path)
        self.assertEqual(first["rates_set"], 5)  # the vehicle that already had a rate is left alone
        self.assertEqual(first["added"], [s[0] for s in SAMPLES])
        self.assertEqual(first["rentable"], 6 + len(SAMPLES))
        conn = connect(path)
        try:
            self.assertEqual(conn.execute("SELECT daily_rate FROM vehicles WHERE id = 1").fetchone()[0], 2222)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM vehicles WHERE qr_token IS NULL").fetchone()[0], 0)
        finally:
            conn.close()
        again = run(path)
        self.assertEqual((again["rates_set"], again["added"], again["rentable"]), (0, [], first["rentable"]))
        self.assertEqual(run(path, add_samples=False)["added"], [])
