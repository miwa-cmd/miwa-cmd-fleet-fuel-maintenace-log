import unittest
from datetime import date

from exceptions import ValidationError
from services import validation as v

TODAY = date(2026, 12, 6)
FUEL = {"log_date": "2026-12-01", "odometer_km": 1000, "liters": 40, "price_per_liter": 60, "full_tank": True}


class TestVehicleValidation(unittest.TestCase):
    GOOD = {"plate": "abc 1234", "kind": "Jeepney", "make_model": "Isuzu Elf", "year": 2019, "odometer_km": 5000}

    def test_valid_vehicle_is_cleaned(self):
        clean = v.validate_vehicle(self.GOOD)
        self.assertEqual(clean["plate"], "ABC 1234")
        self.assertEqual(clean["kind"], "jeepney")

    def test_bad_plate(self):
        with self.assertRaises(ValidationError):
            v.validate_vehicle({**self.GOOD, "plate": "12345678"})

    def test_bad_kind(self):
        with self.assertRaises(ValidationError):
            v.validate_vehicle({**self.GOOD, "kind": "tricycle"})

    def test_negative_odometer(self):
        with self.assertRaises(ValidationError):
            v.validate_vehicle({**self.GOOD, "odometer_km": -1})

    def test_missing_field_message(self):
        data = dict(self.GOOD)
        del data["make_model"]
        with self.assertRaisesRegex(ValidationError, "Make and model is required"):
            v.validate_vehicle(data)


class TestFuelValidation(unittest.TestCase):
    def test_total_cost_is_computed(self):
        self.assertEqual(v.validate_fuel(FUEL, TODAY)["total_cost"], 2400.0)

    def test_liters_boundaries(self):
        v.validate_fuel({**FUEL, "liters": 1}, TODAY)
        v.validate_fuel({**FUEL, "liters": 300}, TODAY)
        for bad in (0.99, 300.01, "abc", None, True):
            with self.assertRaises(ValidationError):
                v.validate_fuel({**FUEL, "liters": bad}, TODAY)

    def test_price_boundaries(self):
        with self.assertRaises(ValidationError):
            v.validate_fuel({**FUEL, "price_per_liter": 19.99}, TODAY)

    def test_future_date_rejected_but_today_ok(self):
        v.validate_fuel({**FUEL, "log_date": "2026-12-06"}, TODAY)
        with self.assertRaises(ValidationError):
            v.validate_fuel({**FUEL, "log_date": "2026-12-07"}, TODAY)

    def test_other_date_formats(self):
        self.assertEqual(v.parse_date("11/22/2026", today=TODAY).isoformat(), "2026-11-22")
        with self.assertRaises(ValidationError):
            v.parse_date("22nd of Nov", today=TODAY)

    def test_whole_odometer_required(self):
        with self.assertRaises(ValidationError):
            v.validate_fuel({**FUEL, "odometer_km": 1000.5}, TODAY)


class TestOtherValidation(unittest.TestCase):
    def test_month(self):
        self.assertEqual(v.parse_month("2026-11"), "2026-11")
        for bad in ("2026-13", "2026-1", "Nov 2026", None):
            with self.assertRaises(ValidationError):
                v.parse_month(bad)

    def test_user_password_rules(self):
        base = {"username": "Juan_01", "full_name": "Juan Cruz", "role": "driver", "password": "abcdefg1"}
        self.assertEqual(v.validate_user(base)["username"], "juan_01")
        for pw in ("short1", "onlyletters", "12345678"):
            with self.assertRaises(ValidationError):
                v.validate_user({**base, "password": pw})
        with self.assertRaises(ValidationError):
            v.validate_user({**base, "role": "admin"})

    def test_task_needs_an_interval(self):
        with self.assertRaises(ValidationError):
            v.validate_task({"vehicle_id": 1, "name": "Oil", "category": "Oil"}, TODAY)

    def test_task_category_must_be_maintenance(self):
        with self.assertRaises(ValidationError):
            v.validate_task({"vehicle_id": 1, "name": "x1", "category": "Fuel", "interval_km": 500}, TODAY)


if __name__ == "__main__":
    unittest.main()
