import unittest
from unittest.mock import patch

from db import connect
from exceptions import ExternalServiceError
from tests.helpers import login, make_app

VEHICLE = {"plate": "TST 1234", "kind": "van", "make_model": "Toyota Hiace", "year": 2021, "odometer_km": 1000}
FUEL = {"vehicle_id": None, "log_date": "2026-12-05", "odometer_km": None, "liters": 40, "price_per_liter": 60,
        "full_tank": True}


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.app, self.tmp = make_app()
        self.addCleanup(self.tmp.cleanup)
        self.client = self.app.test_client()

    def as_user(self, username):
        res = login(self.client, username)
        self.assertEqual(res.status_code, 200)

    def first_vehicle(self):
        self.as_user("owner01")
        return self.client.get("/api/vehicles").get_json()[0]


class TestAuth(ApiTestCase):
    def test_login_success_and_me(self):
        self.as_user("driver01")
        me = self.client.get("/api/me").get_json()
        self.assertEqual(me["role"], "driver")
        self.assertNotIn("password_hash", me)

    def test_wrong_password_is_401_with_error_format(self):
        res = login(self.client, "owner01", "wrongpass1")
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.get_json(), {"error": "Invalid username or password"})

    def test_api_requires_login(self):
        res = self.client.get("/api/vehicles")
        self.assertEqual(res.status_code, 401)
        self.assertIn("error", res.get_json())

    def test_pages_redirect_to_login(self):
        res = self.client.get("/vehicles")
        self.assertEqual(res.status_code, 302)
        self.assertTrue(res.headers["Location"].endswith("/login"))

    def test_register_new_user_then_use_session(self):
        res = self.client.post("/api/register", json={"username": "new_user1", "full_name": "New User",
                                                      "role": "renter", "password": "secret123"})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.get_json()["role"], "renter")
        self.assertEqual(self.client.get("/api/me").get_json()["username"], "new_user1")

    def test_public_signup_cannot_make_staff_accounts(self):
        for role in ("owner", "driver", "mechanic"):
            res = self.client.post("/api/register", json={"username": "sneaky_" + role, "full_name": "Sneaky",
                                                          "role": role, "password": "secret123"})
            self.assertEqual(res.status_code, 403, role)
        self.assertEqual(self.client.get("/api/me").status_code, 401)  # and nobody got logged in

    def test_register_validation_and_duplicate(self):
        bad = self.client.post("/api/register", json={"username": "x", "full_name": "A", "role": "renter", "password": "1"})
        self.assertEqual(bad.status_code, 400)
        dup = self.client.post("/api/register", json={"username": "owner01", "full_name": "Dup User",
                                                      "role": "renter", "password": "secret123"})
        self.assertEqual(dup.status_code, 409)

    def test_logout_returns_204(self):
        self.as_user("owner01")
        self.assertEqual(self.client.post("/api/logout").status_code, 204)
        self.assertEqual(self.client.get("/api/me").status_code, 401)

    def test_non_json_body_is_400(self):
        res = self.client.post("/api/login", data="plain text", content_type="text/plain")
        self.assertEqual(res.status_code, 400)

    def test_unknown_api_route_is_json_404(self):
        res = self.client.get("/api/nothing-here")
        self.assertEqual(res.status_code, 404)
        self.assertIn("error", res.get_json())


class TestVehicles(ApiTestCase):
    def test_crud_flow_and_status_codes(self):
        self.as_user("owner01")
        created = self.client.post("/api/vehicles", json=VEHICLE)
        self.assertEqual(created.status_code, 201)
        vid = created.get_json()["id"]
        self.assertEqual(self.client.get(f"/api/vehicles/{vid}").status_code, 200)
        upd = self.client.put(f"/api/vehicles/{vid}", json={**VEHICLE, "make_model": "Nissan Urvan"})
        self.assertEqual(upd.get_json()["make_model"], "Nissan Urvan")
        self.assertEqual(self.client.delete(f"/api/vehicles/{vid}").status_code, 204)
        self.assertEqual(self.client.get(f"/api/vehicles/{vid}").status_code, 404)

    def test_duplicate_plate_is_409(self):
        self.as_user("owner01")
        self.client.post("/api/vehicles", json=VEHICLE)
        self.assertEqual(self.client.post("/api/vehicles", json=VEHICLE).status_code, 409)

    def test_validation_error_is_400(self):
        self.as_user("owner01")
        res = self.client.post("/api/vehicles", json={**VEHICLE, "plate": "bad"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("Plate", res.get_json()["error"])
        self.assertEqual(self.client.put("/api/vehicles/1", json={**VEHICLE, "year": 1900}).status_code, 400)

    def test_driver_cannot_create_vehicle_403(self):
        self.as_user("driver01")
        self.assertEqual(self.client.post("/api/vehicles", json=VEHICLE).status_code, 403)

    def test_list_includes_efficiency_fields(self):
        self.as_user("mechanic01")
        first = self.client.get("/api/vehicles").get_json()[0]
        for key in ("avg_km_per_liter", "rating", "benchmark_kmpl"):
            self.assertIn(key, first)
        self.assertIsNotNone(first["avg_km_per_liter"])
        self.assertNotIn("avg_cost_per_km", first)  # a mechanic sees km/L but not fuel money
        self.as_user("owner01")
        self.assertIn("avg_cost_per_km", self.client.get("/api/vehicles").get_json()[0])

    def test_efficiency_endpoint(self):
        vehicle = self.first_vehicle()
        data = self.client.get(f"/api/vehicles/{vehicle['id']}/efficiency").get_json()
        self.assertGreater(len(data["segments"]), 0)
        self.assertEqual(self.client.get("/api/vehicles/9999/efficiency").status_code, 404)

    def test_vehicle_odometer_cannot_drop_below_fuel_logs(self):
        vehicle = self.first_vehicle()
        body = {k: vehicle[k] for k in ("plate", "kind", "make_model", "year")}
        body["odometer_km"] = 5
        self.assertEqual(self.client.put(f"/api/vehicles/{vehicle['id']}", json=body).status_code, 409)

    def test_unknown_driver_is_400(self):
        self.as_user("owner01")
        self.assertEqual(self.client.post("/api/vehicles", json={**VEHICLE, "driver_id": 99999}).status_code, 400)


class TestFuelLogs(ApiTestCase):
    def body(self, vehicle, **kw):
        return {**FUEL, "vehicle_id": vehicle["id"], "odometer_km": vehicle["odometer_km"] + 400, **kw}

    def test_driver_can_add_and_vehicle_odometer_moves(self):
        vehicle = self.first_vehicle()
        self.as_user("driver01")
        res = self.client.post("/api/fuel-logs", json=self.body(vehicle))
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.get_json()["total_cost"], 2400.0)
        after = self.client.get(f"/api/vehicles/{vehicle['id']}").get_json()
        self.assertEqual(after["odometer_km"], vehicle["odometer_km"] + 400)

    def test_lower_odometer_is_409(self):
        vehicle = self.first_vehicle()
        res = self.client.post("/api/fuel-logs", json=self.body(vehicle, odometer_km=vehicle["odometer_km"] - 1))
        self.assertEqual(res.status_code, 409)

    def test_invalid_input_is_400(self):
        vehicle = self.first_vehicle()
        for bad in ({"liters": 0}, {"price_per_liter": "free"}, {"log_date": "2099-01-01"}, {"liters": None}):
            res = self.client.post("/api/fuel-logs", json=self.body(vehicle, **bad))
            self.assertEqual(res.status_code, 400, bad)

    def test_unknown_vehicle_is_404(self):
        self.as_user("owner01")
        res = self.client.post("/api/fuel-logs", json={**FUEL, "vehicle_id": 9999, "odometer_km": 10})
        self.assertEqual(res.status_code, 404)

    def test_mechanic_cannot_add_fuel_403(self):
        vehicle = self.first_vehicle()
        self.as_user("mechanic01")
        self.assertEqual(self.client.post("/api/fuel-logs", json=self.body(vehicle)).status_code, 403)

    def test_edit_and_delete(self):
        vehicle = self.first_vehicle()
        created = self.client.post("/api/fuel-logs", json=self.body(vehicle)).get_json()
        put = self.client.put(f"/api/fuel-logs/{created['id']}", json=self.body(vehicle, liters=50))
        self.assertEqual(put.status_code, 200)
        self.assertEqual(put.get_json()["total_cost"], 3000.0)
        self.assertEqual(self.client.delete(f"/api/fuel-logs/{created['id']}").status_code, 204)
        self.assertEqual(self.client.delete(f"/api/fuel-logs/{created['id']}").status_code, 404)

    def test_driver_cannot_delete_403(self):
        vehicle = self.first_vehicle()
        created = self.client.post("/api/fuel-logs", json=self.body(vehicle)).get_json()
        self.as_user("driver01")
        self.assertEqual(self.client.delete(f"/api/fuel-logs/{created['id']}").status_code, 403)

    def test_list_filter_and_limit(self):
        vehicle = self.first_vehicle()
        rows = self.client.get(f"/api/fuel-logs?vehicle_id={vehicle['id']}&limit=3").get_json()
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r["vehicle_id"] == vehicle["id"] for r in rows))
        self.assertEqual(self.client.get("/api/fuel-logs?limit=0").status_code, 400)


class TestMaintenanceAndReports(ApiTestCase):
    def test_alerts_sorted_most_urgent_first(self):
        self.as_user("mechanic01")
        alerts = self.client.get("/api/maintenance/alerts").get_json()
        rank = {"overdue": 0, "due_soon": 1, "ok": 2}
        ranks = [rank[a["state"]] for a in alerts]
        self.assertEqual(ranks, sorted(ranks))
        self.assertEqual(self.client.get("/api/maintenance/alerts?state=bogus").status_code, 400)

    def test_attention_filter_excludes_ok(self):
        self.as_user("owner01")
        alerts = self.client.get("/api/maintenance/alerts?state=attention").get_json()
        self.assertTrue(all(a["state"] != "ok" for a in alerts))

    def test_logging_a_service_resets_the_task(self):
        self.as_user("mechanic01")
        task = self.client.get("/api/maintenance/tasks").get_json()[0]
        body = {"vehicle_id": task["vehicle_id"], "task_id": task["id"], "category": task["category"],
                "description": "Oil change done", "service_date": "2026-12-05",
                "odometer_km": task["current_odometer"], "cost": 2500}
        res = self.client.post("/api/maintenance/records", json=body)
        self.assertEqual(res.status_code, 201)
        alerts = self.client.get("/api/maintenance/alerts").get_json()
        mine = next(a for a in alerts if a["task_id"] == task["id"])
        self.assertEqual(mine["state"], "ok")

    def test_record_with_other_vehicles_task_is_400(self):
        self.as_user("owner01")
        tasks = self.client.get("/api/maintenance/tasks").get_json()
        other = next(t for t in tasks if t["vehicle_id"] != tasks[0]["vehicle_id"])
        body = {"vehicle_id": tasks[0]["vehicle_id"], "task_id": other["id"], "category": "Oil",
                "description": "wrong task", "service_date": "2026-12-01", "odometer_km": 10, "cost": 1}
        self.assertEqual(self.client.post("/api/maintenance/records", json=body).status_code, 400)

    def test_driver_cannot_log_service_403(self):
        self.as_user("driver01")
        self.assertEqual(self.client.post("/api/maintenance/records", json={}).status_code, 403)

    def test_add_schedule_needs_interval(self):
        vehicle = self.first_vehicle()
        res = self.client.post("/api/maintenance/tasks", json={"vehicle_id": vehicle["id"], "name": "Belt check", "category": "Engine"})
        self.assertEqual(res.status_code, 400)
        ok = self.client.post("/api/maintenance/tasks", json={"vehicle_id": vehicle["id"], "name": "Filter swap",
                                                              "category": "Filters", "interval_km": 6000})
        self.assertEqual(ok.status_code, 201)

    def test_delete_record(self):
        self.as_user("owner01")
        record = self.client.get("/api/maintenance/records?limit=1").get_json()[0]
        self.assertEqual(self.client.delete(f"/api/maintenance/records/{record['id']}").status_code, 204)
        self.assertEqual(self.client.delete(f"/api/maintenance/records/{record['id']}").status_code, 404)

    def test_monthly_report_shape_and_totals(self):
        self.as_user("owner01")
        month = self.client.get("/api/reports/monthly?month=2026-10").get_json()
        totals = month["totals"]
        self.assertAlmostEqual(totals["total_cost"], totals["fuel_cost"] + totals["maintenance_cost"], places=2)
        self.assertAlmostEqual(month["categories"]["total"], totals["total_cost"], places=1)
        self.assertEqual(month["categories"]["name"], "All expenses")

    def test_monthly_report_all_in_cost_per_km_includes_maintenance(self):
        self.as_user("owner01")
        response = self.client.get("/api/reports/monthly?month=2026-10")
        self.assertEqual(response.status_code, 200)
        totals = response.get_json()["totals"]

        self.assertGreater(totals["fuel_cost"], 0)
        self.assertGreater(totals["maintenance_cost"], 0)
        self.assertGreater(totals["km"], 0)
        expected = (totals["fuel_cost"] + totals["maintenance_cost"]) / totals["km"]
        self.assertAlmostEqual(totals["all_in_cost_per_km"], expected, places=2)

    def test_monthly_report_empty_month_has_no_cost_per_km(self):
        self.as_user("owner01")
        response = self.client.get("/api/reports/monthly?month=2020-01")
        self.assertEqual(response.status_code, 200)
        totals = response.get_json()["totals"]

        self.assertEqual(totals["km"], 0)
        self.assertIsNone(totals["all_in_cost_per_km"])

    def test_report_rejects_bad_month(self):
        self.as_user("owner01")
        self.assertEqual(self.client.get("/api/reports/monthly?month=2026-13").status_code, 400)

    def test_chart_is_png(self):
        self.as_user("owner01")
        res = self.client.get("/api/reports/monthly.png?month=2026-10")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data.startswith(b"\x89PNG"))

    def test_empty_month_chart_still_works(self):
        self.as_user("owner01")
        self.assertEqual(self.client.get("/api/reports/monthly.png?month=2020-01").status_code, 200)


class TestPipelineAndExternal(ApiTestCase):
    def test_pipeline_never_run(self):
        self.as_user("owner01")
        self.assertEqual(self.client.get("/api/pipeline/last").get_json()["status"], "never run")

    def test_owner_runs_pipeline(self):
        self.as_user("owner01")
        res = self.client.post("/api/pipeline/run")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(len(res.get_json()["stages"]), 5)
        self.assertEqual(self.client.get("/api/pipeline/last").get_json()["status"], "done")

    def test_driver_cannot_run_pipeline(self):
        self.as_user("driver01")
        self.assertEqual(self.client.post("/api/pipeline/run").status_code, 403)

    @patch("app.osrm.route_distance_km", return_value=42.5)
    def test_route_distance_uses_mocked_service(self, mocked):
        self.as_user("driver01")
        res = self.client.get("/api/route-distance?lat1=15.1&lon1=120.5&lat2=15.0&lon2=120.6")
        self.assertEqual(res.get_json(), {"distance_km": 42.5})
        mocked.assert_called_once()

    @patch("app.osrm.route_distance_km", side_effect=ExternalServiceError("Route service is unavailable. Please try again later."))
    def test_route_distance_failure_is_friendly_502(self, _mocked):
        self.as_user("driver01")
        res = self.client.get("/api/route-distance?lat1=15.1&lon1=120.5&lat2=15.0&lon2=120.6")
        self.assertEqual(res.status_code, 502)
        self.assertIn("unavailable", res.get_json()["error"])

    def test_route_distance_missing_params_400(self):
        self.as_user("driver01")
        self.assertEqual(self.client.get("/api/route-distance?lat1=15.1").status_code, 400)

    def test_health_and_pages_render(self):
        self.assertEqual(self.client.get("/api/health").get_json(), {"status": "ok"})
        self.assertEqual(self.client.get("/login").status_code, 200)
        self.as_user("owner01")
        for path in ("/", "/vehicles", "/fuel", "/maintenance", "/rentals", "/users", "/labels", "/reports", "/pipeline",
                     "/compare", "/architecture"):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_sql_injection_attempt_is_harmless(self):
        self.as_user("owner01")
        res = self.client.get("/api/fuel-logs?vehicle_id=1%20OR%201=1")
        self.assertEqual(res.status_code, 400)
        res = login(self.client, "owner01' --", "x")
        self.assertEqual(res.status_code, 401)


class TestSeedCounts(ApiTestCase):
    def test_seed_creates_every_role_and_tables(self):
        conn = connect(self.app.config["DATABASE"])
        try:
            roles = dict(conn.execute("SELECT role, COUNT(*) FROM users GROUP BY role").fetchall())
            self.assertEqual(roles, {"owner": 3, "driver": 3, "mechanic": 3, "renter": 3})
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0], 4)
            hashes = [r[0] for r in conn.execute("SELECT password_hash FROM users")]
            self.assertTrue(all(h != "demo12345" and ":" in h for h in hashes))
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
