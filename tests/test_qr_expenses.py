"""QR page, expense list (category, totals, paging) and QR images."""
import unittest

from db import connect
from services import expenses, qr
from services.validation import normalize_plate
from tests.test_api import ApiTestCase


class QrCase(ApiTestCase):
    def owner_vehicle(self):
        self.as_user("owner01")
        return self.client.get("/api/vehicles").get_json()[0]

    def sheet(self, client, vehicle):
        return client.get(f"/q/{vehicle['qr_token']}")


class TestQrPage(QrCase):
    def test_every_vehicle_has_its_own_token(self):
        self.as_user("owner01")
        tokens = [v["qr_token"] for v in self.client.get("/api/vehicles").get_json()]
        self.assertEqual(len(set(tokens)), 4)
        self.assertTrue(all(len(t) >= 16 for t in tokens))

    def test_scanning_without_login_shows_plate_and_price_only(self):
        v = self.owner_vehicle()
        html = self.sheet(self.app.test_client(), v).get_data(as_text=True)
        self.assertIn(v["plate"], html)
        self.assertIn("per day to rent", html)
        self.assertIn("Log in", html)
        for private in ('id="expense-card"', 'id="fuel-form"', 'id="record-form"', 'id="book-form"', "Rental income"):
            self.assertNotIn(private, html)

    def test_unknown_token_is_404(self):
        self.assertEqual(self.app.test_client().get("/q/not-a-real-code").status_code, 404)

    def test_each_role_gets_its_own_sections(self):
        v = self.owner_vehicle()
        mine = self.split_driver_vehicle()
        wanted = {
            "owner01": (v, ['id="expense-card"', 'id="fuel-form"', 'id="record-form"', "Rental income"], ['id="book-form"']),
            "driver01": (mine, ['id="expense-card"', 'id="fuel-form"'], ['id="record-form"', "Rental income", 'id="book-form"']),
            "mechanic01": (v, ['id="expense-card"', 'id="record-form"'], ['id="fuel-form"', "Rental income", 'id="book-form"']),
            "renter01": (v, ['id="book-form"'], ['id="expense-card"', 'id="fuel-form"', 'id="record-form"', "Rental income"]),
        }
        for username, (vehicle, present, absent) in wanted.items():
            self.as_user(username)
            html = self.sheet(self.client, vehicle).get_data(as_text=True)
            for text in present:
                self.assertIn(text, html, f"{username} should see {text}")
            for text in absent:
                self.assertNotIn(text, html, f"{username} must not see {text}")

    def split_driver_vehicle(self):
        self.as_user("driver01")
        return self.client.get("/api/vehicles").get_json()[0]

    def test_driver_scanning_someone_elses_vehicle_sees_no_records(self):
        mine = self.split_driver_vehicle()
        self.as_user("owner01")
        other = next(v for v in self.client.get("/api/vehicles").get_json() if v["id"] != mine["id"]
                     and v["driver_id"] != mine["driver_id"])
        self.as_user("driver01")
        html = self.sheet(self.client, other).get_data(as_text=True)
        self.assertNotIn('id="expense-card"', html)
        self.assertNotIn('id="fuel-form"', html)

    def test_login_link_keeps_the_scanned_page_and_blocks_other_sites(self):
        v = self.owner_vehicle()
        html = self.sheet(self.app.test_client(), v).get_data(as_text=True)
        self.assertIn("/login?next=/q/" + v["qr_token"], html)
        evil = self.app.test_client().get("/login?next=//evil.example").get_data(as_text=True)
        self.assertIn('data-next="/"', evil)
        good = self.app.test_client().get("/login?next=/q/abc").get_data(as_text=True)
        self.assertIn('data-next="/q/abc"', good)


class TestQrImages(QrCase):
    def test_owner_gets_svg_and_png(self):
        v = self.owner_vehicle()
        svg = self.client.get(f"/api/vehicles/{v['id']}/qr.svg")
        self.assertEqual((svg.status_code, svg.mimetype), (200, "image/svg+xml"))
        self.assertTrue(svg.data.startswith(b"<svg"))
        png = self.client.get(f"/api/vehicles/{v['id']}/qr.png")
        self.assertTrue(png.data.startswith(b"\x89PNG"))
        self.assertIn("attachment", png.headers["Content-Disposition"])
        self.assertEqual(self.client.get(f"/api/vehicles/{v['id']}/qr.gif").status_code, 400)

    def test_only_owner_gets_qr_images_and_labels(self):
        v = self.owner_vehicle()
        self.as_user("driver01")
        self.assertEqual(self.client.get(f"/api/vehicles/{v['id']}/qr.svg").status_code, 403)
        self.assertEqual(self.client.get("/labels").status_code, 403)

    def test_labels_use_configured_public_url(self):
        self.app.config["PUBLIC_BASE_URL"] = "https://fleet.example.ph/"
        v = self.owner_vehicle()
        html = self.client.get("/labels").get_data(as_text=True)
        self.assertIn(f"https://fleet.example.ph/q/{v['qr_token']}", html)
        one = self.client.get(f"/labels?vehicle_id={v['id']}").get_data(as_text=True)
        self.assertEqual(one.count('class="label"'), 1)

    def test_scan_url_and_encoding(self):
        self.assertEqual(qr.scan_url("https://a.test/", "tok"), "https://a.test/q/tok")
        self.assertIn(b"viewBox", qr.qr_svg("https://a.test/q/tok").encode())


class TestExpenseList(QrCase):
    def ledger(self, vehicle, query=""):
        res = self.client.get(f"/api/vehicles/{vehicle['id']}/expenses{query}")
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()

    def test_total_matches_fuel_plus_maintenance(self):
        v = self.owner_vehicle()
        data = self.ledger(v, "?limit=500")
        conn = connect(self.app.config["DATABASE"])
        try:
            fuel = conn.execute("SELECT SUM(total_cost) FROM fuel_logs WHERE vehicle_id = ?", (v["id"],)).fetchone()[0]
            maint = conn.execute("SELECT SUM(cost) FROM maintenance_records WHERE vehicle_id = ?", (v["id"],)).fetchone()[0]
        finally:
            conn.close()
        self.assertAlmostEqual(data["amount"], fuel + maint, places=1)
        self.assertEqual(data["total"], len(data["items"]))
        self.assertAlmostEqual(sum(c["total"] for c in data["by_category"]), data["amount"], places=1)
        dates = [i["date"] for i in data["items"]]
        self.assertEqual(dates, sorted(dates, reverse=True))

    def test_category_filter_keeps_category_totals(self):
        v = self.owner_vehicle()
        everything = self.ledger(v, "?limit=500")
        fuel = self.ledger(v, "?category=Fuel&limit=500")
        self.assertTrue(fuel["items"] and all(i["category"] == "Fuel" for i in fuel["items"]))
        self.assertEqual(fuel["by_category"], everything["by_category"])  # chips still show every category
        self.assertEqual(self.client.get(f"/api/vehicles/{v['id']}/expenses?category=Bogus").status_code, 400)

    def test_paging_has_no_overlap(self):
        v = self.owner_vehicle()
        first = self.ledger(v, "?limit=4&offset=0")
        second = self.ledger(v, "?limit=4&offset=4")
        keys = lambda d: {(i["source"], i["id"]) for i in d["items"]}
        self.assertEqual(len(first["items"]), 4)
        self.assertFalse(keys(first) & keys(second))
        self.assertEqual(first["total"], second["total"])

    def test_month_filter(self):
        v = self.owner_vehicle()
        data = self.ledger(v, "?month=2026-10&limit=500")
        self.assertTrue(all(i["date"].startswith("2026-10") for i in data["items"]))
        self.assertEqual(self.client.get(f"/api/vehicles/{v['id']}/expenses?month=oct").status_code, 400)

    def test_driver_sees_fuel_only_and_mechanic_maintenance_only(self):
        self.as_user("driver01")
        mine = self.client.get("/api/vehicles").get_json()[0]
        self.assertEqual({c["category"] for c in self.ledger(mine)["by_category"]}, {"Fuel"})
        self.as_user("mechanic01")
        cats = {c["category"] for c in self.ledger(mine)["by_category"]}
        self.assertTrue(cats and "Fuel" not in cats)
        self.assertEqual(self.ledger(mine, "?category=Fuel")["items"], [])  # asking for Fuel gives nothing

    def test_renter_and_anonymous_are_refused(self):
        v = self.owner_vehicle()
        self.as_user("renter01")
        self.assertEqual(self.client.get(f"/api/vehicles/{v['id']}/expenses").status_code, 403)
        self.assertEqual(self.app.test_client().get(f"/api/vehicles/{v['id']}/expenses").status_code, 401)

    def test_new_service_shows_up_in_the_list(self):
        v = self.owner_vehicle()
        before = self.ledger(v, "?limit=500")["total"]
        self.as_user("mechanic01")
        body = {"vehicle_id": v["id"], "category": "Repairs", "description": "Replace alternator",
                "service_date": "2026-12-05", "odometer_km": v["odometer_km"], "cost": 4500}
        self.assertEqual(self.client.post("/api/maintenance/records", json=body).status_code, 201)
        self.as_user("owner01")
        after = self.ledger(v, "?limit=500")
        self.assertEqual(after["total"], before + 1)
        self.assertIn("Repairs", {c["category"] for c in after["by_category"]})


class TestPlateFormat(unittest.TestCase):
    def test_normalize_plate(self):
        for raw in ("abc1234", "ABC-1234", " abc  123 ", "AbC 1234"):
            self.assertRegex(normalize_plate(raw), r"^[A-Z]{3} \d{3,4}$")
        self.assertEqual(normalize_plate("abc-1234"), "ABC 1234")
        for bad in ("12345678", "AB 1234", "ABCD 1234", "ABC 12", ""):
            self.assertIsNone(normalize_plate(bad))
