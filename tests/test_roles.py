"""Role-based access: each role sees and does different things."""
import unittest

from tests.helpers import login, make_app

VEHICLE = {"plate": "QRS 4321", "kind": "van", "make_model": "Nissan Urvan", "year": 2020, "odometer_km": 1000}


class RoleTestCase(unittest.TestCase):
    def setUp(self):
        self.app, self.tmp = make_app()
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def as_user(self, username):
        self.assertEqual(login(self.client, username).status_code, 200)

    def my_vehicle_ids(self):
        return {v["id"] for v in self.client.get("/api/vehicles").get_json()}


class TestRegistration(RoleTestCase):
    def body(self, role, username="newbie01"):
        return {"username": username, "full_name": "New Person", "role": role, "password": "secret123"}

    def test_public_signup_cannot_make_driver_or_mechanic(self):
        for role in ("driver", "mechanic"):
            self.assertEqual(self.client.post("/api/register", json=self.body(role)).status_code, 403)

    def test_owner_creates_staff_account_that_can_log_in(self):
        self.as_user("owner01")
        res = self.client.post("/api/users", json=self.body("mechanic"))
        self.assertEqual(res.status_code, 201)
        self.assertNotIn("password_hash", res.get_json())
        other = self.app.test_client()
        self.assertEqual(login(other, "newbie01", "secret123").status_code, 200)
        self.assertEqual(other.get("/api/me").get_json()["role"], "mechanic")

    def test_only_owner_can_create_or_list_users(self):
        for who in ("driver01", "mechanic01"):
            self.as_user(who)
            self.assertEqual(self.client.post("/api/users", json=self.body("driver")).status_code, 403)
            self.assertEqual(self.client.get("/api/users").status_code, 403)


class TestDriverScope(RoleTestCase):
    def test_driver_sees_only_assigned_vehicles(self):
        self.as_user("owner01")
        everything = self.my_vehicle_ids()
        self.as_user("driver01")
        mine = self.my_vehicle_ids()
        self.assertTrue(mine and mine < everything)
        other = next(iter(everything - mine))
        self.assertEqual(self.client.get(f"/api/vehicles/{other}").status_code, 403)
        self.assertEqual(self.client.get(f"/api/vehicles/{other}/efficiency").status_code, 403)
        self.assertEqual(self.client.get(f"/api/fuel-logs?vehicle_id={other}").status_code, 403)
        self.assertEqual(self.client.get(f"/api/maintenance/tasks?vehicle_id={other}").status_code, 403)

    def test_driver_lists_contain_only_own_vehicles(self):
        self.as_user("driver01")
        mine = self.my_vehicle_ids()
        fuel = self.client.get("/api/fuel-logs").get_json()
        self.assertTrue(fuel and {row["vehicle_id"] for row in fuel} <= mine)
        for url in ("/api/maintenance/tasks", "/api/maintenance/records", "/api/maintenance/alerts"):
            rows = self.client.get(url).get_json()
            self.assertTrue({row["vehicle_id"] for row in rows} <= mine, url)

    def test_driver_cannot_log_fuel_for_someone_elses_vehicle(self):
        self.as_user("owner01")
        everything = self.my_vehicle_ids()
        self.as_user("driver01")
        other = next(iter(everything - self.my_vehicle_ids()))
        body = {"vehicle_id": other, "log_date": "2026-12-01", "odometer_km": 999999, "liters": 20, "price_per_liter": 60}
        self.assertEqual(self.client.post("/api/fuel-logs", json=body).status_code, 403)

    def test_driver_cannot_open_owner_data(self):
        self.as_user("driver01")
        self.assertEqual(self.client.get("/api/reports/monthly?month=2026-11").status_code, 403)
        self.assertEqual(self.client.get("/api/pipeline/last").status_code, 403)
        self.assertEqual(self.client.get("/api/users").status_code, 403)


class TestMechanicScope(RoleTestCase):
    def test_mechanic_has_no_fuel_or_report_access(self):
        self.as_user("mechanic01")
        for url in ("/api/fuel-logs", "/api/reports/monthly?month=2026-11", "/api/pipeline/last"):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_mechanic_sees_every_vehicle_and_task(self):
        self.as_user("owner01")
        everything = self.my_vehicle_ids()
        self.as_user("mechanic01")
        self.assertEqual(self.my_vehicle_ids(), everything)
        self.assertEqual(self.client.get("/api/maintenance/tasks").status_code, 200)


class TestPagesAndMenu(RoleTestCase):
    def test_pages_are_blocked_by_role(self):
        blocked = {"driver01": ["/reports", "/pipeline", "/team", "/compare"],
                   "mechanic01": ["/fuel", "/reports", "/pipeline", "/team", "/compare"]}
        for who, paths in blocked.items():
            self.as_user(who)
            for path in paths:
                res = self.client.get(path)
                self.assertEqual(res.status_code, 302, (who, path))
                self.assertTrue(res.headers["Location"].endswith("/"), (who, path))

    def test_owner_opens_every_page(self):
        self.as_user("owner01")
        for path in ("/", "/vehicles", "/fuel", "/maintenance", "/reports", "/pipeline", "/team", "/compare"):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_menu_only_shows_allowed_pages(self):
        self.as_user("driver01")
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('href="/fuel"', html)
        for hidden in ("/reports", "/pipeline", "/team"):
            self.assertNotIn(f'href="{hidden}"', html)
        self.as_user("owner01")
        self.assertIn('href="/team"', self.client.get("/").get_data(as_text=True))
