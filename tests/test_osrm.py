import unittest
from unittest.mock import MagicMock, patch

import requests

from exceptions import ExternalServiceError, ValidationError
from services import osrm


def fake_response(payload, status_ok=True):
    res = MagicMock()
    res.json.return_value = payload
    if not status_ok:
        res.raise_for_status.side_effect = requests.HTTPError("500")
    return res


class TestOsrm(unittest.TestCase):
    def setUp(self):
        osrm.clear_cache()

    @patch("services.osrm.requests.get")
    def test_success_converts_meters_to_km(self, get):
        get.return_value = fake_response({"code": "Ok", "routes": [{"distance": 12345.6}]})
        self.assertEqual(osrm.route_distance_km(15.1, 120.5, 15.0, 120.6), 12.3)
        self.assertEqual(get.call_args.kwargs["timeout"], 5)

    @patch("services.osrm.requests.get")
    def test_second_identical_call_uses_cache(self, get):
        get.return_value = fake_response({"code": "Ok", "routes": [{"distance": 1000}]})
        osrm.route_distance_km(15.1, 120.5, 15.0, 120.6)
        osrm.route_distance_km(15.1, 120.5, 15.0, 120.6)
        self.assertEqual(get.call_count, 1)

    @patch("services.osrm.requests.get", side_effect=requests.Timeout("slow"))
    def test_timeout_becomes_friendly_error(self, _get):
        with self.assertRaisesRegex(ExternalServiceError, "unavailable"):
            osrm.route_distance_km(15.1, 120.5, 15.0, 120.6)

    @patch("services.osrm.requests.get")
    def test_http_error_becomes_friendly_error(self, get):
        get.return_value = fake_response({}, status_ok=False)
        with self.assertRaises(ExternalServiceError):
            osrm.route_distance_km(15.1, 120.5, 15.0, 120.6)

    @patch("services.osrm.requests.get")
    def test_no_route_found(self, get):
        get.return_value = fake_response({"code": "NoRoute", "routes": []})
        with self.assertRaisesRegex(ExternalServiceError, "No driving route"):
            osrm.route_distance_km(15.1, 120.5, 15.0, 120.6)

    @patch("services.osrm.requests.get")
    def test_bad_coordinates_never_call_the_network(self, get):
        with self.assertRaises(ValidationError):
            osrm.route_distance_km(95, 120.5, 15.0, 120.6)       # latitude boundary
        get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
