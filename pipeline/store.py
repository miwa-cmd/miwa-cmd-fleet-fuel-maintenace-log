"""Stage 5: save accepted rows to SQLite. Rows that break odometer order are rejected."""
from exceptions import FleetError
from pipeline.base import PipelineStage
from services import repo


class StoreStage(PipelineStage):
    name = "store"

    def __init__(self, conn):
        super().__init__()
        self.conn = conn

    def process(self, records):
        stored = []
        for row in records:
            vehicle = repo.find_vehicle_by_plate_key(self.conn, row["plate_key"])
            if vehicle is None:
                self.reject(row["_row"], f"unknown plate {row['plate'].strip().upper()}")
                continue
            clean = {k: row[k] for k in ("log_date", "odometer_km", "liters", "price_per_liter",
                                          "total_cost", "full_tank")}
            try:
                repo.insert_fuel_log(self.conn, vehicle["id"], clean, commit=False)
            except FleetError as exc:
                self.reject(row["_row"], exc.message)
                continue
            stored.append(row)
        self.conn.commit()
        return stored
