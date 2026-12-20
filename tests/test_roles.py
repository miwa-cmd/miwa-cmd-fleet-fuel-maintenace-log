"""Role-based access: every role sees and does only its own part, enforced on the server."""
from tests.test_api import FUEL, VEHICLE, ApiTestCase


class RoleCase(ApiTestCase):
    def vehicles_as(self, username):
        self.as_user(username)
        return self.client.get("/api/vehicles").get_json()

    def split(self):
        """(driver01's vehicles, everyone else's vehicles)."""
        mine = self.vehicles_as("driver01")
        self.as_user("owner01")
        all_ids = {v["id"] for v in self.client.get("/api/vehicles").get_json()}
        return mine, all_ids - {v["id"] for v in mine}


class TestDriver(RoleCase):
    def test_driver_sees_only_assigned_vehicles(self):
        mine, others = self.split()
        self.assertTrue(mine and others)
        self.as_user("driver01")
        total = self.client.get("/api/vehicles")
        self.assertEqual(total.headers["X-Total-Count"], str(len(mine)))

    def test_driver_blocked_from_other_vehicles(self):
        _, others = self.split()
        other = next(iter(others))
        self.as_user("driver01")
        self.assertEqual(self.client.get(f"/api/vehicles/{other}").status_code, 403)
        self.assertEqual(self.client.get(f"/api/vehicles/{other}/efficiency").status_code, 403)
        self.assertEqual(self.client.get(f"/api/vehicles/{other}/expenses").status_code, 403)
        self.assertEqual(self.client.get(f"/api/fuel-logs?vehicle_id={other}").status_code, 403)
        body = {**FUEL, "vehicle_id": other, "odometer_km": 999999}
        self.assertEqual(self.client.post("/api/fuel-logs", json=body).status_code, 403)

    def test_driver_fuel_list_only_has_own_vehicles(self):
        mine, _ = self.split()
        self.as_user("driver01")
        rows = self.client.get("/api/fuel-logs?limit=500").get_json()
        self.assertTrue(rows)
        self.assertTrue({r["vehicle_id"] for r in rows} <= {v["id"] for v in mine})

    def test_driver_can_log_fuel_on_own_vehicle(self):
        mine, _ = self.split()
        v = mine[0]
        self.as_user("driver01")
        body = {**FUEL, "vehicle_id": v["id"], "odometer_km": v["odometer_km"] + 300}
        self.assertEqual(self.client.post("/api/fuel-logs", json=body).status_code, 201)

    def test_driver_cannot_edit_a_log_of_another_vehicle(self):
        _, others = self.split()
        self.as_user("owner01")
        log = next(l for l in self.client.get("/api/fuel-logs?limit=500").get_json() if l["vehicle_id"] in others)
        self.as_user("driver01")
        body = {k: log[k] for k in ("log_date", "odometer_km", "liters", "price_per_liter")}
        self.assertEqual(self.client.put(f"/api/fuel-logs/{log['id']}", json=body).status_code, 403)

    def test_driver_alerts_are_scoped_and_other_areas_closed(self):
        mine, _ = self.split()
        self.as_user("driver01")
        alerts = self.client.get("/api/maintenance/alerts").get_json()
        self.assertTrue({a["vehicle_id"] for a in alerts} <= {v["id"] for v in mine})
        for path in ("/api/reports/monthly", "/api/pipeline/last", "/api/users", "/api/rentals",
                     "/api/maintenance/records", "/api/maintenance/tasks"):
            self.assertEqual(self.client.get(path).status_code, 403, path)


class TestMechanic(RoleCase):
    def test_mechanic_has_no_fuel_access(self):
        self.as_user("mechanic01")
        self.assertEqual(self.client.get("/api/fuel-logs").status_code, 403)
        self.assertEqual(self.client.get("/api/reports/monthly").status_code, 403)
        self.assertEqual(self.client.get("/api/rentals").status_code, 403)
        v = self.client.get("/api/vehicles").get_json()[0]
        self.assertEqual(self.client.get(f"/api/vehicles/{v['id']}/efficiency").status_code, 403)

    def test_mechanic_can_read_service_data_and_all_vehicles(self):
        self.as_user("mechanic01")
        self.assertEqual(self.client.get("/api/maintenance/records").status_code, 200)
        self.assertEqual(self.client.get("/api/maintenance/tasks").status_code, 200)
        self.assertEqual(len(self.client.get("/api/vehicles").get_json()), 4)


class TestRenter(RoleCase):
    def test_renter_cannot_read_fleet_data(self):
        self.as_user("renter01")
        for path in ("/api/vehicles", "/api/fuel-logs", "/api/maintenance/alerts", "/api/maintenance/records",
                     "/api/reports/monthly", "/api/users", "/api/pipeline/last"):
            self.assertEqual(self.client.get(path).status_code, 403, path)

    def test_renter_vehicle_list_has_no_internal_fields(self):
        self.as_user("renter01")
        rows = self.client.get("/api/rentable-vehicles").get_json()
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(set(row), {"id", "plate", "kind_label", "make_model", "year", "daily_rate"})

    def test_renter_home_is_rent_page_and_staff_pages_are_closed(self):
        self.as_user("renter01")
        res = self.client.get("/")
        self.assertEqual(res.status_code, 302)
        self.assertTrue(res.headers["Location"].endswith("/rent"))
        self.assertEqual(self.client.get("/rent").status_code, 200)
        for path in ("/vehicles", "/fuel", "/reports", "/users", "/rentals", "/labels"):
            self.assertEqual(self.client.get(path).status_code, 403, path)


class TestPagesPerRole(RoleCase):
    def test_pages_match_the_role(self):
        expected = {"driver01": {"/": 200, "/vehicles": 200, "/fuel": 200, "/maintenance": 200, "/reports": 403,
                                 "/users": 403, "/rent": 403},
                    "mechanic01": {"/": 200, "/vehicles": 200, "/fuel": 403, "/maintenance": 200, "/rentals": 403}}
        for username, pages in expected.items():
            self.as_user(username)
            for path, status in pages.items():
                self.assertEqual(self.client.get(path).status_code, status, f"{username} {path}")

    def test_menu_only_lists_own_pages(self):
        self.as_user("mechanic01")
        html = self.client.get("/maintenance").get_data(as_text=True)
        self.assertNotIn('href="/fuel"', html)
        self.assertNotIn('href="/reports"', html)
        self.assertIn('href="/maintenance"', html)


class TestUsers(RoleCase):
    def test_owner_creates_staff_who_can_log_in(self):
        self.as_user("owner01")
        body = {"username": "new_driver", "full_name": "New Driver", "role": "driver", "password": "secret123"}
        self.assertEqual(self.client.post("/api/users", json=body).status_code, 201)
        res = self.client.get("/api/users?role=driver&limit=2")
        self.assertEqual(len(res.get_json()), 2)
        self.assertEqual(res.headers["X-Total-Count"], "4")
        self.assertNotIn("password_hash", res.get_data(as_text=True))
        other = self.app.test_client()
        self.assertEqual(other.post("/api/login", json={"username": "new_driver", "password": "secret123"}).status_code, 200)

    def test_non_owner_cannot_manage_users(self):
        self.as_user("driver01")
        self.assertEqual(self.client.post("/api/users", json={}).status_code, 403)
        self.assertEqual(self.client.delete("/api/users/1").status_code, 403)

    def test_owner_cannot_delete_self_but_can_delete_others(self):
        self.as_user("owner01")
        me = self.client.get("/api/me").get_json()["id"]
        self.assertEqual(self.client.delete(f"/api/users/{me}").status_code, 400)
        renter = next(u for u in self.client.get("/api/users?role=renter").get_json())
        self.assertEqual(self.client.delete(f"/api/users/{renter['id']}").status_code, 204)
        self.assertEqual(self.client.delete(f"/api/users/{renter['id']}").status_code, 404)

    def test_bad_role_filter_is_400(self):
        self.as_user("owner01")
        self.assertEqual(self.client.get("/api/users?role=admin").status_code, 400)


class TestVehicleFields(RoleCase):
    def test_blank_plate_gets_temporary_numbers_and_plates_are_formatted(self):
        self.as_user("owner01")
        body = {k: v for k, v in VEHICLE.items() if k != "plate"}
        first = self.client.post("/api/vehicles", json=body).get_json()
        second = self.client.post("/api/vehicles", json={**body, "plate": ""}).get_json()
        self.assertEqual((first["plate"], second["plate"]), ("NEW 0001", "NEW 0002"))
        typed = self.client.post("/api/vehicles", json={**VEHICLE, "plate": "xyz-5678"}).get_json()
        self.assertEqual(typed["plate"], "XYZ 5678")
        again = self.client.post("/api/vehicles", json={**VEHICLE, "plate": "XYZ5678"})
        self.assertEqual(again.status_code, 409)  # same plate typed another way is still a duplicate

    def test_edit_without_plate_or_rate_keeps_them(self):
        self.as_user("owner01")
        v = self.client.post("/api/vehicles", json={**VEHICLE, "daily_rate": 3000}).get_json()
        body = {k: v[k] for k in ("kind", "make_model", "year", "odometer_km")}
        kept = self.client.put(f"/api/vehicles/{v['id']}", json=body).get_json()
        self.assertEqual((kept["plate"], kept["daily_rate"]), ("TST 1234", 3000))
        cleared = self.client.put(f"/api/vehicles/{v['id']}", json={**body, "daily_rate": 0}).get_json()
        self.assertEqual(cleared["daily_rate"], 0)

    def test_negative_rate_is_400(self):
        self.as_user("owner01")
        self.assertEqual(self.client.post("/api/vehicles", json={**VEHICLE, "daily_rate": -5}).status_code, 400)
