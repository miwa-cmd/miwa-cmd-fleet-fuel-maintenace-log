import unittest

from exceptions import OdometerError, ValidationError
from services import calculations as calc


def entry(odo, liters, cost, full=1, day="2026-11-01"):
    return {"odometer_km": odo, "liters": liters, "total_cost": cost, "full_tank": full, "log_date": day}


class TestBasicMath(unittest.TestCase):
    def test_km_per_liter_positive(self):
        self.assertEqual(calc.km_per_liter(500, 50), 10.0)

    def test_km_per_liter_rounds_to_two_decimals(self):
        self.assertEqual(calc.km_per_liter(100, 3), 33.33)

    def test_zero_distance_is_rejected_boundary(self):
        with self.assertRaises(ValidationError):
            calc.km_per_liter(0, 10)

    def test_negative_liters_rejected(self):
        with self.assertRaises(ValidationError):
            calc.km_per_liter(100, -5)

    def test_cost_per_km(self):
        self.assertEqual(calc.cost_per_km(600, 400), 1.5)

    def test_cost_per_km_zero_distance(self):
        with self.assertRaises(ValidationError):
            calc.cost_per_km(100, 0)

    def test_peso_uses_power_of_ten(self):
        self.assertEqual(calc.peso(10.456), 10.46)
        self.assertEqual(calc.peso(10.456, 0), 10)

    def test_milestone_and_cycle(self):
        self.assertEqual(calc.next_service_milestone(12340, 5000), 15000)
        self.assertEqual(calc.next_service_milestone(15000, 5000), 20000)  # exactly on a milestone
        self.assertEqual(calc.km_into_cycle(12340, 5000), 2340)


class TestComputeEfficiency(unittest.TestCase):
    def test_full_to_full(self):
        segs = calc.compute_efficiency([entry(1000, 40, 2400), entry(1400, 50, 3000)])
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0]["distance_km"], 400)
        self.assertEqual(segs[0]["km_per_liter"], 8.0)
        self.assertEqual(segs[0]["cost_per_km"], 7.5)

    def test_partial_fill_is_added_to_next_full(self):
        segs = calc.compute_efficiency([entry(1000, 40, 2400), entry(1200, 10, 600, full=0), entry(1400, 40, 2400)])
        self.assertEqual(segs[0]["liters"], 50.0)
        self.assertEqual(segs[0]["fuel_cost"], 3000.0)

    def test_needs_two_full_tanks(self):
        self.assertEqual(calc.compute_efficiency([entry(1000, 40, 2400)]), [])
        self.assertEqual(calc.compute_efficiency([]), [])

    def test_duplicate_odometer_raises(self):
        with self.assertRaises(OdometerError):
            calc.compute_efficiency([entry(1000, 40, 2400), entry(1000, 40, 2400)])

    def test_input_order_does_not_matter(self):
        segs = calc.compute_efficiency([entry(1400, 50, 3000), entry(1000, 40, 2400)])
        self.assertEqual(segs[0]["distance_km"], 400)

    def test_summarize_is_weighted(self):
        segs = calc.compute_efficiency([entry(0, 1, 1), entry(100, 10, 600), entry(500, 40, 2400)])
        s = calc.summarize(segs)
        self.assertEqual(s["total_km"], 500)
        self.assertEqual(s["avg_km_per_liter"], 10.0)

    def test_summarize_empty(self):
        self.assertIsNone(calc.summarize([])["avg_km_per_liter"])


class TestQuickCalculator(unittest.TestCase):
    def run_cli(self, answers):
        from io import StringIO
        from unittest.mock import patch
        from scripts import quick_efficiency
        out = StringIO()
        with patch("builtins.input", side_effect=answers), patch("sys.stdout", out):
            quick_efficiency.main()
        return out.getvalue()

    def test_valid_inputs(self):
        text = self.run_cli(["15000", "15400", "40", "60"])
        self.assertIn("10.0 km/L", text)
        self.assertIn("PHP 6.0", text)

    def test_retries_on_bad_input_then_reports_error_when_distance_is_negative(self):
        text = self.run_cli(["", "abc", "-4", "15400", "15000", "40", "60"])
        self.assertIn("Please type a number.", text)
        self.assertIn("greater than zero", text)
        self.assertIn("Cannot compute", text)


if __name__ == "__main__":
    unittest.main()
