"""Stage 3: normalize values and drop duplicates (uses a set)."""
from models.vehicle import plate_key
from pipeline.base import PipelineStage


class CleanStage(PipelineStage):
    name = "clean"

    def process(self, records):
        seen = set()
        cleaned = []
        for row in records:
            key = plate_key(row["plate"])
            marker = (key, row["odometer_km"])
            if marker in seen:
                self.reject(row["_row"], f"duplicate reading {row['odometer_km']} km for {row['plate'].strip().upper()}")
                continue
            seen.add(marker)
            cleaned.append({**row, "plate_key": key, "log_date": row["log_date"].isoformat()})
        cleaned.sort(key=lambda r: (r["plate_key"], r["odometer_km"]))
        return cleaned
