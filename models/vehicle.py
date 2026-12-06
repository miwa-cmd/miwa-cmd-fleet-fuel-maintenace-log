"""Vehicle domain model: classes, objects, inheritance, polymorphism, access modifiers."""
import re

from exceptions import OdometerError


def plate_key(plate):
    """'abc-1234' and 'ABC 1234' both become 'ABC1234' (used to match plates)."""
    return re.sub(r"[^A-Z0-9]", "", str(plate).upper())


class Vehicle:
    """Base class. Subclasses override class attributes and expected_daily_km()."""

    KIND = "vehicle"
    LABEL = "Vehicle"
    BENCHMARK_KMPL = 8.0
    SERVICE_INTERVAL_KM = 5000

    def __init__(self, plate, make_model, year, odometer_km=0, vehicle_id=None):
        self.id = vehicle_id
        self.plate = plate
        self.make_model = make_model
        self.year = year
        self._odometer_km = odometer_km            # protected: change via record_odometer()
        self.__plate_key = plate_key(plate)        # private (name-mangled)

    @property
    def odometer_km(self):
        return self._odometer_km

    def record_odometer(self, reading):
        if reading < self._odometer_km:
            raise OdometerError(
                f"Odometer {reading} km is lower than the last reading {self._odometer_km} km"
            )
        self._odometer_km = reading

    def matches_plate(self, other_plate):
        return self.__plate_key == plate_key(other_plate)

    def expected_daily_km(self):
        return 100

    def days_to_cover(self, km):
        """Days needed to drive `km` at this vehicle's usual daily distance (rounded up)."""
        daily = self.expected_daily_km()
        return -(-int(km) // daily)  # ceiling division using //

    def efficiency_rating(self, kmpl):
        ratio = kmpl / self.BENCHMARK_KMPL
        if ratio >= 1.0:
            return "good"
        elif ratio >= 0.8:
            return "fair"
        else:
            return "poor"

    def describe(self):
        return f"{self.LABEL} {self.plate} ({self.make_model}, {self.year})"


class Jeepney(Vehicle):
    KIND = "jeepney"
    LABEL = "Jeepney"
    BENCHMARK_KMPL = 6.0
    SERVICE_INTERVAL_KM = 3000

    def expected_daily_km(self):          # overrides Vehicle.expected_daily_km
        return 180

    def describe(self):                   # overrides Vehicle.describe
        return f"{super().describe()} - passenger route unit"


class DeliveryVan(Vehicle):
    KIND = "van"
    LABEL = "Delivery van"
    BENCHMARK_KMPL = 9.0
    SERVICE_INTERVAL_KM = 5000

    def expected_daily_km(self):
        return 120


VEHICLE_CLASSES = {"jeepney": Jeepney, "van": DeliveryVan}


def vehicle_from_row(row):
    """Build the right subclass from a database row (polymorphic factory)."""
    cls = VEHICLE_CLASSES.get(row["kind"], Vehicle)
    return cls(row["plate"], row["make_model"], row["year"], row["odometer_km"], row["id"])
