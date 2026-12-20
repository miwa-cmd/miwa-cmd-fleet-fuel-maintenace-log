"""Things added with the new look: the to-do summary, vehicle search and CSV export."""
import csv
import io
import unittest

from services.exporting import safe_cell, to_csv
from tests.test_api import VEHICLE
from tests.test_payments import MOBILE, PayCase
from tests.test_roles import RoleCase


class TestSummary(PayCase):
    def summary(self, user):
        self.as_user(user)
        res = self.client.get("/api/summary")
        self.assertEqual(res.status_code, 200)
        return res.get_json()

    def test_owner_counts_match_the_lists(self):
        pending = self.book(self.vehicle()).get_json()
        s = self.summary("owner01")
        self.assertGreaterEqual(s["pending_rentals"], 1)
        self.as_user("owner01")
        self.assertEqual(s["pending_rentals"], int(self.client.get("/api/rentals?status=pending&limit=1").headers["X-Total-Count"]))
        self.assertEqual(s["open_requests"], int(self.client.get("/api/maintenance/requests?status=open&limit=1").headers["X-Total-Count"]))
        self.assertEqual(s["overdue_jobs"] + s["due_soon_jobs"], len(self.client.get("/api/maintenance/alerts?state=attention").get_json()))
        for key in ("month", "spent_month", "collected_month", "unpaid_rentals"):
            self.assertIn(key, s)
        self.move(pending["id"], "confirmed")
        self.assertGreaterEqual(self.summary("owner01")["unpaid_rentals"], 1)

    def test_collected_this_month_counts_paid_bookings(self):
        before = self.summary("owner01")["collected_month"]
        rental = self.confirmed_booking()
        self.as_user("owner01")
        self.client.post(f"/api/rentals/{rental['id']}/payments", json={"method": "cash"})
        after = self.summary("owner01")["collected_month"]
        self.assertAlmostEqual(after - before, rental["total_price"], places=1)

    def test_each_role_only_gets_its_own_numbers(self):
        self.assertNotIn("spent_month", self.summary("mechanic01"))
        self.assertNotIn("pending_rentals", self.summary("driver01"))
        renter = self.summary("renter01")
        self.assertEqual(set(renter), {"role", "to_pay", "waiting"})

    def test_driver_summary_is_limited_to_own_vehicles(self):
        driver = self.summary("driver01")
        owner = self.summary("owner01")
        self.assertLessEqual(driver["overdue_jobs"], owner["overdue_jobs"])

    def test_renter_to_pay_goes_down_after_paying(self):
        rental = self.confirmed_booking()
        before = self.summary("renter01")["to_pay"]
        self.assertGreaterEqual(before, 1)
        self.paid(rental)
        self.assertEqual(self.summary("renter01")["to_pay"], before - 1)

    def test_summary_needs_login(self):
        self.assertEqual(self.app.test_client().get("/api/summary").status_code, 401)


class TestSearch(RoleCase):
    def test_vehicle_search_by_plate_and_model_ignores_spaces_and_case(self):
        self.as_user("owner01")
        self.client.post("/api/vehicles", json={**VEHICLE, "plate": "QRS 4321", "make_model": "Zastava Pickup"})
        for text in ("qrs", "QRS 4321", "qrs4321", "4321", "zastava", "PICKUP"):
            rows = self.client.get(f"/api/vehicles?q={text}").get_json()
            self.assertEqual([v["plate"] for v in rows], ["QRS 4321"], text)
        self.assertEqual(self.client.get("/api/vehicles?q=zzzz").get_json(), [])
        res = self.client.get("/api/vehicles?q=qrs&limit=5")
        self.assertEqual(res.headers["X-Total-Count"], "1")

    def test_search_never_widens_what_a_driver_can_see(self):
        mine = self.vehicles_as("driver01")
        _, others = self.split()
        self.as_user("owner01")
        other_plate = next(v["plate"] for v in self.client.get("/api/vehicles").get_json() if v["id"] in others)
        self.as_user("driver01")
        self.assertEqual(self.client.get(f"/api/vehicles?q={other_plate}").get_json(), [])
        self.assertTrue(self.client.get(f"/api/vehicles?q={mine[0]['plate']}").get_json())

    def test_rentable_search(self):
        self.as_user("renter01")
        everything = self.client.get("/api/rentable-vehicles?limit=100").get_json()
        plate = everything[0]["plate"]
        found = self.client.get(f"/api/rentable-vehicles?q={plate.lower()}&limit=100").get_json()
        self.assertEqual([v["plate"] for v in found], [plate])


class TestCsv(PayCase):
    vehicles_as = RoleCase.vehicles_as
    split = RoleCase.split

    def parse(self, response):
        text = response.get_data(as_text=True)
        self.assertTrue(text.startswith("\ufeff"))
        return list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))

    def test_expenses_csv_matches_the_list(self):
        self.as_user("owner01")
        v = self.client.get("/api/vehicles").get_json()[0]
        res = self.client.get(f"/api/vehicles/{v['id']}/expenses.csv")
        self.assertEqual((res.status_code, res.mimetype), (200, "text/csv"))
        self.assertIn("attachment", res.headers["Content-Disposition"])
        rows = self.parse(res)
        data = self.client.get(f"/api/vehicles/{v['id']}/expenses?limit=500").get_json()
        self.assertEqual(rows[0], ["Date", "Category", "Details", "Odometer (km)", "Amount (PHP)"])
        self.assertEqual(len(rows) - 1, data["total"])
        self.assertAlmostEqual(sum(float(r[4]) for r in rows[1:]), data["amount"], places=1)

    def test_expenses_csv_follows_role_limits(self):
        mine = self.vehicles_as("driver01")[0]
        self.as_user("driver01")
        rows = self.parse(self.client.get(f"/api/vehicles/{mine['id']}/expenses.csv"))
        self.assertEqual({r[1] for r in rows[1:]}, {"Fuel"})
        self.as_user("mechanic01")
        self.assertNotIn("Fuel", {r[1] for r in self.parse(self.client.get(f"/api/vehicles/{mine['id']}/expenses.csv"))[1:]})
        self.as_user("renter01")
        self.assertEqual(self.client.get(f"/api/vehicles/{mine['id']}/expenses.csv").status_code, 403)
        _, others = self.split()
        self.as_user("driver01")
        self.assertEqual(self.client.get(f"/api/vehicles/{next(iter(others))}/expenses.csv").status_code, 403)

    def test_payments_csv_is_owner_only_and_lists_paid_bookings(self):
        rental = self.confirmed_booking()
        payment = self.paid(rental)
        self.as_user("owner01")
        rows = self.parse(self.client.get("/api/payments.csv"))
        self.assertEqual(rows[0][:3], ["Date", "Reference", "Customer"])
        self.assertIn(payment["reference"], [r[1] for r in rows[1:]])
        for user in ("renter01", "driver01", "mechanic01"):
            self.as_user(user)
            self.assertEqual(self.client.get("/api/payments.csv").status_code, 403, user)

    def test_cells_that_look_like_formulas_are_made_plain(self):
        self.assertEqual(safe_cell("=SUM(A1:A9)"), "'=SUM(A1:A9)")
        self.assertEqual(safe_cell("+1"), "'+1")
        self.assertEqual(safe_cell("@cmd"), "'@cmd")
        self.assertEqual(safe_cell("Oil change"), "Oil change")
        self.assertEqual(safe_cell(1500.5), 1500.5)
        text = to_csv(["a"], [["=HYPERLINK(\"http://x\")"]])
        self.assertIn("'=HYPERLINK", text)


if __name__ == "__main__":
    unittest.main()
