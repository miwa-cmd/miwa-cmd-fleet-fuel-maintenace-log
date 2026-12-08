
import unittest
from datetime import date

from exceptions import ValidationError
from services import validation as v


TODAY = date(2026, 12, 8)

RECORD = {
    "vehicle_id": 1,
    "category": "Oil",
    "description": "Engine oil replacement",
    "service_date": "2026-12-01",
    "odometer_km": 15000,
    "cost": 1200,
}


class TestMaintenanceRecordValidation(unittest.TestCase):

    def test_valid_record(self):
        result = v.validate_record(RECORD, TODAY)

        self.assertEqual(result["cost"], 1200.0)
        self.assertEqual(result["category"], "Oil")
        self.assertIsNone(result["task_id"])

    def test_zero_cost_is_accepted(self):
        result = v.validate_record(
            {**RECORD, "cost": 0}, TODAY
        )
        self.assertEqual(result["cost"], 0.0)

    def test_maximum_cost_is_accepted(self):
        result = v.validate_record(
            {**RECORD, "cost": 1000000}, TODAY
        )
        self.assertEqual(result["cost"], 1000000.0)

    def test_negative_cost_is_rejected(self):
        with self.assertRaises(ValidationError):
            v.validate_record(
                {**RECORD, "cost": -1}, TODAY
            )

    def test_excessive_cost_is_rejected(self):
        with self.assertRaises(ValidationError):
            v.validate_record(
                {**RECORD, "cost": 1000000.01}, TODAY
            )

    def test_fuel_category_is_rejected(self):
        with self.assertRaises(ValidationError):
            v.validate_record(
                {**RECORD, "category": "Fuel"}, TODAY
            )

    def test_future_service_date_is_rejected(self):
        with self.assertRaises(ValidationError):
            v.validate_record(
                {**RECORD, "service_date": "2026-12-09"},
                TODAY
            )

    def test_missing_description_is_rejected(self):
        data = dict(RECORD)
        del data["description"]

        with self.assertRaisesRegex(
            ValidationError, "Description is required"
        ):
            v.validate_record(data, TODAY)


if __name__ == "__main__":
    unittest.main()
