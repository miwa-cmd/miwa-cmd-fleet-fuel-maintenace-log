import unittest
from datetime import date

from exceptions import OdometerError
from models.maintenance import CATEGORY_TREE, MaintenanceTask, leaf_categories, rollup
from models.vehicle import DeliveryVan, Jeepney, Vehicle, plate_key, vehicle_from_row


class TestVehicleClasses(unittest.TestCase):
    def setUp(self):
        self.jeep = Jeepney("ABC 1234", "Isuzu Elf", 2018, 50000, 1)
        self.van = DeliveryVan("XYZ 987", "Nissan Urvan", 2020, 30000, 2)

    def test_inheritance(self):
        self.assertIsInstance(self.jeep, Vehicle)
        self.assertTrue(issubclass(DeliveryVan, Vehicle))

    def test_overridden_methods_differ(self):
        self.assertEqual(self.jeep.expected_daily_km(), 180)
        self.assertEqual(self.van.expected_daily_km(), 120)
        self.assertEqual(Vehicle("AAA 111", "x", 2000).expected_daily_km(), 100)

    def test_describe_override_calls_super(self):
        self.assertIn("passenger route unit", self.jeep.describe())
        self.assertNotIn("passenger", self.van.describe())

    def test_days_to_cover_rounds_up(self):
        self.assertEqual(self.jeep.days_to_cover(180), 1)
        self.assertEqual(self.jeep.days_to_cover(181), 2)
        self.assertEqual(self.jeep.days_to_cover(0), 0)

    def test_rating_thresholds_per_type(self):
        self.assertEqual(self.jeep.efficiency_rating(6.0), "good")   # exactly on benchmark
        self.assertEqual(self.jeep.efficiency_rating(5.0), "fair")
        self.assertEqual(self.jeep.efficiency_rating(3.0), "poor")
        self.assertEqual(self.van.efficiency_rating(6.0), "poor")    # same km/L, stricter van target

    def test_odometer_cannot_go_backwards(self):
        with self.assertRaises(OdometerError):
            self.jeep.record_odometer(49999)
        self.jeep.record_odometer(50500)
        self.assertEqual(self.jeep.odometer_km, 50500)

    def test_private_plate_key(self):
        self.assertTrue(self.jeep.matches_plate("abc-1234"))
        self.assertFalse(self.jeep.matches_plate("ABC 9999"))
        self.assertFalse(hasattr(self.jeep, "__plate_key"))      # name-mangled, not plain
        self.assertTrue(hasattr(self.jeep, "_Vehicle__plate_key"))

    def test_factory_picks_subclass(self):
        row = {"kind": "van", "plate": "AAA 111", "make_model": "m", "year": 2020, "odometer_km": 1, "id": 9}
        self.assertIsInstance(vehicle_from_row(row), DeliveryVan)
        self.assertEqual(plate_key("ab c-12 34"), "ABC1234")


class TestMaintenanceTask(unittest.TestCase):
    TODAY = date(2026, 12, 6)

    def task(self, **kw):
        base = dict(name="Oil change", category="Oil", interval_km=5000, interval_days=180,
                    last_done_km=10000, last_done_date="2026-11-01")
        base.update(kw)
        return MaintenanceTask(**base)

    def test_ok(self):
        self.assertEqual(self.task().status(11000, self.TODAY)["state"], "ok")

    def test_due_soon_by_mileage_boundary(self):
        self.assertEqual(self.task().status(14500, self.TODAY)["state"], "due_soon")   # 500 km left
        self.assertEqual(self.task().status(14499, self.TODAY)["state"], "ok")         # 501 km left

    def test_overdue_by_mileage_boundary(self):
        st = self.task().status(15000, self.TODAY)    # 0 km left
        self.assertEqual(st["state"], "overdue")
        self.assertEqual(st["reason"], "mileage")

    def test_overdue_by_date(self):
        st = self.task(last_done_date="2026-05-01").status(11000, self.TODAY)
        self.assertEqual(st["state"], "overdue")
        self.assertEqual(st["reason"], "date")

    def test_due_today_is_due_soon(self):
        st = self.task(last_done_date="2026-06-09").status(11000, self.TODAY)    # +180 days = Dec 6
        self.assertEqual(st["days_left"], 0)
        self.assertEqual(st["state"], "due_soon")

    def test_date_only_schedule(self):
        st = self.task(interval_km=None, last_done_km=None).status(99999, self.TODAY)
        self.assertIsNone(st["remaining_km"])
        self.assertEqual(st["state"], "ok")

    def test_never_serviced_uses_milestone(self):
        st = self.task(last_done_km=None, last_done_date=None, interval_days=None).status(12340, self.TODAY)
        self.assertEqual(st["due_km"], 15000)


class TestRecursion(unittest.TestCase):
    def test_leaf_categories(self):
        self.assertEqual(leaf_categories(), {"Fuel", "Oil", "Filters", "Battery", "Brakes", "Tires", "Repairs", "Other"})

    def test_rollup_totals_children(self):
        tree = rollup("All", CATEGORY_TREE, {"Fuel": 100, "Oil": 10, "Filters": 5, "Brakes": 20, "Tires": 1})
        self.assertEqual(tree["total"], 136)
        maintenance = next(c for c in tree["children"] if c["name"] == "Maintenance")
        self.assertEqual(maintenance["total"], 36)
        engine = next(c for c in maintenance["children"] if c["name"] == "Engine")
        self.assertEqual(engine["total"], 15)

    def test_rollup_base_case_missing_cost_is_zero(self):
        self.assertEqual(rollup("Brakes", {}, {})["total"], 0)


if __name__ == "__main__":
    unittest.main()
