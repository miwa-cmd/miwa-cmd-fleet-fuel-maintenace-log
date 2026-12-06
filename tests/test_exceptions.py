import unittest

from exceptions import (AuthError, DuplicateError, ExternalServiceError, FleetError, NotFoundError,
                        OdometerError, PermissionDenied, PipelineError, ValidationError)


class TestCustomExceptions(unittest.TestCase):
    def test_status_codes(self):
        expected = {ValidationError: 400, AuthError: 401, PermissionDenied: 403, NotFoundError: 404,
                    DuplicateError: 409, OdometerError: 409, ExternalServiceError: 502, PipelineError: 500}
        for cls, status in expected.items():
            with self.assertRaises(FleetError) as ctx:
                raise cls("boom")
            self.assertEqual(ctx.exception.status, status)
            self.assertEqual(ctx.exception.message, "boom")

    def test_status_can_be_overridden(self):
        self.assertEqual(FleetError("x", status=418).status, 418)

    def test_all_are_fleet_errors(self):
        for cls in (ValidationError, AuthError, NotFoundError, OdometerError):
            self.assertTrue(issubclass(cls, FleetError))


if __name__ == "__main__":
    unittest.main()
