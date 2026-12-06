"""Stage 4: business rules. Compute total cost and km per liter for each import."""
from pipeline.base import PipelineStage
from services.calculations import compute_efficiency


class ProcessStage(PipelineStage):
    name = "process"
    MIN_PLAUSIBLE_KMPL = 2.0
    MAX_PLAUSIBLE_KMPL = 40.0

    def process(self, records):
        output = []
        for row in records:
            output.append({**row, "total_cost": round(row["liters"] * row["price_per_liter"], 2), "kmpl": None})
        by_plate = {}
        for row in output:
            by_plate.setdefault(row["plate_key"], []).append(row)
        for rows in by_plate.values():
            lookup = {r["odometer_km"]: r for r in rows}
            for seg in compute_efficiency(rows):
                row = lookup[seg["odometer_km"]]
                row["kmpl"] = seg["km_per_liter"]
                if not self.MIN_PLAUSIBLE_KMPL <= seg["km_per_liter"] <= self.MAX_PLAUSIBLE_KMPL:
                    self.reject(row["_row"], f"implausible efficiency {seg['km_per_liter']} km/L")
        flagged = {e["row"] for e in self.errors}
        return [r for r in output if r["_row"] not in flagged]
