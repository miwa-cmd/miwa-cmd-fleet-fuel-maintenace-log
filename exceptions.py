"""Custom exception classes. Every one carries the HTTP status the API should use."""


class FleetError(Exception):
    """Base class for all errors this system raises on purpose."""

    status = 400

    def __init__(self, message, status=None):
        super().__init__(message)
        self.message = message
        if status is not None:
            self.status = status


class ValidationError(FleetError):
    status = 400


class AuthError(FleetError):
    status = 401


class PermissionDenied(FleetError):
    status = 403


class NotFoundError(FleetError):
    status = 404


class GoneError(FleetError):
    """A code that existed but cannot be used any more (used, expired, replaced). Different from "never existed"."""

    status = 410


class DuplicateError(FleetError):
    status = 409


class ConflictError(FleetError):
    """The request is fine on its own but clashes with the current state (dates already booked, wrong status)."""

    status = 409


class OdometerError(FleetError):
    """Odometer went backwards or does not fit between neighbouring fuel logs."""

    status = 409


class ExternalServiceError(FleetError):
    status = 502


class PipelineError(FleetError):
    status = 500
