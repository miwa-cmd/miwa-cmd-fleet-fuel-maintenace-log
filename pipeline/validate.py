"""Stage 2: reject wrong types, missing fields and out-of-range values."""
from datetime import date

from exceptions import ValidationError
from pipeline.base import PipelineStage
from services.validation import get_number, get_text, parse_date

REQUIRED = ("plate", "date", "odometer_km", "liters", "price_per_liter")


def validate_row(row, today=None):
    for field_name in REQUIRED:
        if str(row.get(field_name) or "").strip() == "":
            raise ValidationError(f"missing {field_name}")
    full_raw = str(row.get("full_tank") or "1").strip().lower()
    if full_raw not in ("1", "0", "yes", "no", "true", "false"):
        raise ValidationError("full_tank must be yes or no")
    liters = get_number(row, "liters", "liters", 1, 300)
    price = get_number(row, "price_per_liter", "price_per_liter", 20, 200)
    return {
        "plate": get_text(row, "plate", "plate", 6, 8),
        "log_date": parse_date(row["date"], "date", today),
        "odometer_km": get_number(row, "odometer_km", "odometer_km", 0, 2_000_000, integer=True),
        "liters": liters,
        "price_per_liter": price,
        "full_tank": 1 if full_raw in ("1", "yes", "true") else 0,
        "_row": row.get("_row"),
    }


class ValidateStage(PipelineStage):
    name = "validate"

    def __init__(self, today=None):
        super().__init__()
        self.today = today or date.today()

    def process(self, records):
        valid = []
        for row in records:
            try:
                valid.append(validate_row(row, self.today))
            except ValidationError as exc:
                self.reject(row.get("_row"), exc.message)
        return valid
