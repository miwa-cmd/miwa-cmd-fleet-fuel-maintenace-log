"""Driver maintenance requests, bulk rental rates, and the per-role page layout (tabs)."""
from tests.test_api import VEHICLE
from tests.test_roles import RoleCase


class RequestCase(RoleCase):
    def my_vehicle(self, username="driver01"):
        return self.vehicles_as(username)[0]

    def report(self, vehicle, text="Brake pedal feels soft", user="driver01", **extra):
        self.as_user(user)
        return self.client.post("/api/maintenance/requests", json={"vehicle_id": vehicle["id"], "description": text, **extra})

    def answer(self, request_id, status, user="mechanic01", **extra):
        self.as_user(user)
        return self.client.patch(f"/api/maintenance/requests/{request_id}", json={"status": status, **extra})


class TestMaintenanceRequests(RequestCase):
    def test_driver_reports_a_problem_on_own_vehicle(self):
        v = self.my_vehicle()
        res = self.report(v, urgency="urgent")
        self.assertEqual(res.status_code, 201)
        item = res.get_json()
        self.assertEqual((item["status"], item["urgency"], item["plate"]), ("open", "urgent", v["plate"]))
        self.assertEqual(item["reporter_name"], self.client.get("/api/me").get_json()["full_name"])

    def test_driver_cannot_report_for_someone_elses_vehicle(self):
        _, others = self.split()
        other = {"id": next(iter(others))}
        self.assertEqual(self.report(other).status_code, 403)

    def test_bad_input_is_400(self):
        v = self.my_vehicle()
        self.assertEqual(self.report(v, "oops").status_code, 400)  # too short to be useful
        self.assertEqual(self.report(v, urgency="whenever").status_code, 400)
        self.assertEqual(self.report(v, "x" * 301).status_code, 400)

    def test_only_five_waiting_requests_per_vehicle(self):
        v = self.my_vehicle()
        for i in range(5):
            self.assertEqual(self.report(v, f"Problem number {i}").status_code, 201)
        self.assertEqual(self.report(v, "One more problem").status_code, 409)

    def test_driver_sees_only_requests_of_own_vehicles_mechanic_sees_all(self):
        mine = self.my_vehicle()
        _, others = self.split()
        self.report(mine, "Mine is making noise")
        self.report({"id": next(iter(others))}, "Someone else's problem", user="owner01")
        self.as_user("driver01")
        own_ids = {v["id"] for v in self.client.get("/api/vehicles").get_json()}
        rows = self.client.get("/api/maintenance/requests?limit=100").get_json()
        self.assertTrue(rows and {r["vehicle_id"] for r in rows} <= own_ids)
        self.as_user("mechanic01")
        everything = self.client.get("/api/maintenance/requests?limit=100")
        self.assertGreater(int(everything.headers["X-Total-Count"]), len(rows))
        self.as_user("renter01")
        self.assertEqual(self.client.get("/api/maintenance/requests").status_code, 403)

    def test_mechanic_answers_and_driver_sees_the_reply(self):
        rid = self.report(self.my_vehicle()).get_json()["id"]
        self.assertEqual(self.answer(rid, "in_progress").get_json()["status"], "in_progress")
        done = self.answer(rid, "done", response="Replaced the brake pads").get_json()
        self.assertEqual((done["status"], done["response"]), ("done", "Replaced the brake pads"))
        self.assertTrue(done["handler_name"])
        self.assertEqual(self.answer(rid, "open").status_code, 409)  # finished requests stay finished
        self.as_user("driver01")
        mine = self.client.get("/api/maintenance/requests?status=done&limit=50").get_json()
        self.assertIn("Replaced the brake pads", [r["response"] for r in mine])

    def test_declining_needs_a_reason(self):
        rid = self.report(self.my_vehicle()).get_json()["id"]
        self.assertEqual(self.answer(rid, "declined").status_code, 400)
        res = self.answer(rid, "declined", response="Normal for this model")
        self.assertEqual((res.status_code, res.get_json()["status"]), (200, "declined"))

    def test_driver_can_only_cancel_own_open_request(self):
        v = self.my_vehicle()
        rid = self.report(v).get_json()["id"]
        self.assertEqual(self.answer(rid, "done", user="driver01").status_code, 409)  # a driver cannot close it
        self.assertEqual(self.answer(rid, "cancelled", user="driver02").status_code, 403)  # not their request
        self.assertEqual(self.answer(rid, "cancelled", user="driver01").get_json()["status"], "cancelled")
        again = self.report(v).get_json()["id"]
        self.answer(again, "in_progress")
        self.assertEqual(self.answer(again, "cancelled", user="driver01").status_code, 409)  # work already started

    def test_renter_cannot_answer_and_unknown_status_is_400(self):
        rid = self.report(self.my_vehicle()).get_json()["id"]
        self.assertEqual(self.answer(rid, "done", user="renter01").status_code, 403)
        self.assertEqual(self.answer(rid, "banana").status_code, 400)
        self.assertEqual(self.answer(99999, "done").status_code, 404)

    def test_list_filters_and_orders_urgent_first(self):
        v = self.my_vehicle()
        self.report(v, "Small scratch on the door", urgency="low")
        self.report(v, "Brakes are failing now", urgency="urgent")
        self.as_user("mechanic01")
        rows = self.client.get("/api/maintenance/requests?status=open&limit=100").get_json()
        order = [r["urgency"] for r in rows]
        self.assertEqual(order, sorted(order, key=["urgent", "normal", "low"].index))
        self.assertEqual(self.client.get("/api/maintenance/requests?status=bogus").status_code, 400)

    def test_dashboard_data_for_mechanic_does_not_need_fuel_endpoints(self):
        self.report(self.my_vehicle())
        self.as_user("mechanic01")
        self.assertEqual(self.client.get("/api/maintenance/requests?status=open&limit=8").status_code, 200)
        self.assertEqual(self.client.get("/api/maintenance/alerts?state=attention").status_code, 200)


class TestSchedulesAndRates(RoleCase):
    def test_schedules_are_paged(self):
        self.as_user("mechanic01")
        page = self.client.get("/api/maintenance/tasks?limit=5&offset=0")
        self.assertEqual(len(page.get_json()), 5)
        self.assertGreater(int(page.headers["X-Total-Count"]), 5)
        self.assertGreater(len(self.client.get("/api/maintenance/tasks").get_json()), 5)  # no limit still returns all

    def test_owner_sets_rates_for_vehicles_without_one(self):
        self.as_user("owner01")
        a = self.client.post("/api/vehicles", json={**VEHICLE, "plate": "AAA 1111", "kind": "jeepney"}).get_json()
        b = self.client.post("/api/vehicles", json={**VEHICLE, "plate": "BBB 2222", "kind": "van"}).get_json()
        keep = self.client.post("/api/vehicles", json={**VEHICLE, "plate": "CCC 3333", "kind": "jeepney", "daily_rate": 2000}).get_json()
        res = self.client.post("/api/vehicles/rates", json={"jeepney": 3000, "van": 3500})
        self.assertEqual((res.status_code, res.get_json()["updated"]), (200, 2))
        rates = {v["id"]: v["daily_rate"] for v in self.client.get("/api/vehicles").get_json()}
        self.assertEqual((rates[a["id"]], rates[b["id"]], rates[keep["id"]]), (3000, 3500, 2000))
        self.assertEqual(self.client.post("/api/vehicles/rates", json={"van": 9999}).get_json()["updated"], 0)

    def test_rates_need_a_value_and_only_the_owner_may_set_them(self):
        self.as_user("owner01")
        for body in ({}, {"van": 0}, {"jeepney": -5}, {"van": "abc"}):
            self.assertEqual(self.client.post("/api/vehicles/rates", json=body).status_code, 400, body)
        for user in ("driver01", "mechanic01", "renter01"):
            self.as_user(user)
            self.assertEqual(self.client.post("/api/vehicles/rates", json={"van": 3000}).status_code, 403, user)

    def test_renter_can_book_after_rates_are_set(self):
        self.as_user("owner01")
        v = self.client.post("/api/vehicles", json={**VEHICLE, "plate": "DDD 4444"}).get_json()
        self.as_user("renter01")
        self.assertNotIn(v["id"], [x["id"] for x in self.client.get("/api/rentable-vehicles?limit=100").get_json()])
        self.as_user("owner01")
        self.client.post("/api/vehicles/rates", json={"jeepney": 3000, "van": 3000})
        self.as_user("renter01")
        self.assertIn(v["id"], [x["id"] for x in self.client.get("/api/rentable-vehicles?limit=100").get_json()])


class TestPageLayoutPerRole(RoleCase):
    def html(self, username, path):
        self.as_user(username)
        res = self.client.get(path)
        self.assertEqual(res.status_code, 200, f"{username} {path}")
        return res.get_data(as_text=True)

    def tabs(self, html):
        import re
        return re.findall(r'data-tab="([a-z]+)"', html)

    def test_maintenance_tabs_follow_the_role(self):
        self.assertEqual(self.tabs(self.html("driver01", "/maintenance")), ["due", "requests", "report"])
        self.assertEqual(self.tabs(self.html("mechanic01", "/maintenance")), ["due", "requests", "log", "schedules", "history", "bills"])
        self.assertEqual(self.tabs(self.html("owner01", "/maintenance")), ["due", "requests", "log", "schedules", "history", "bills"])

    def test_driver_page_has_no_staff_forms(self):
        html = self.html("driver01", "/maintenance")
        for staff_only in ('id="record-form"', 'id="task-form"', 'id="records-table"'):
            self.assertNotIn(staff_only, html)
        self.assertIn('id="request-form"', html)
        self.assertIn("My requests", html)

    def test_only_the_first_tab_is_open_on_load(self):
        html = self.html("owner01", "/maintenance")
        self.assertEqual(html.count('data-panel="due" role="tabpanel">'), 1)
        self.assertEqual(html.count('role="tabpanel" hidden'), 5)

    def test_dashboard_is_designed_for_each_role(self):
        mech = self.html("mechanic01", "/")
        self.assertIn('id="board"', mech)  # a job board with lanes, no fuel stats and no tabs
        self.assertNotIn('id="stats"', mech)
        self.assertEqual(self.tabs(mech), [])
        driver = self.html("driver01", "/")
        self.assertIn('id="my-vehicles"', driver)  # a card per vehicle with big buttons
        self.assertEqual(self.tabs(driver), [])
        owner = self.html("owner01", "/")
        self.assertEqual(self.tabs(owner), ["attention", "requests", "efficiency"])
        self.assertIn('id="stats"', owner)
        self.assertIn('id="todo"', owner)

    def test_other_pages_split_lists_from_forms(self):
        self.assertEqual(self.tabs(self.html("owner01", "/vehicles")), ["list", "add", "rates"])
        self.assertEqual(self.tabs(self.html("mechanic01", "/vehicles")), [])  # read only: just the list
        self.assertNotIn('id="vehicle-form"', self.html("driver01", "/vehicles"))
        self.assertEqual(self.tabs(self.html("driver01", "/fuel")), ["logs", "add", "route"])
        self.assertEqual(self.tabs(self.html("owner01", "/rentals")), ["bookings", "walkin"])
        self.assertEqual(self.tabs(self.html("owner01", "/users")), ["accounts", "create"])
        self.assertEqual(self.tabs(self.html("renter01", "/rent")), ["vehicles", "bookings"])

    def test_hidden_attribute_always_wins_in_the_stylesheet(self):
        self.as_user("owner01")
        css = self.client.get("/static/style.css").get_data(as_text=True)
        self.assertIn("[hidden]{display:none!important}", css)  # .grid used to keep hidden boxes on screen
