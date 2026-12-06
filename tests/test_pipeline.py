import csv
import os
import unittest
from datetime import date

from db import connect
from exceptions import PipelineError
from pipeline.acquire import AcquireStage
from pipeline.base import PipelineStage
from pipeline.clean import CleanStage
from pipeline.process import ProcessStage
from pipeline.run import last_run, run_pipeline
from pipeline.store import StoreStage
from pipeline.validate import ValidateStage
from services import repo
from tests.helpers import TODAY, make_app

FIELDS = ["plate", "date", "odometer_km", "liters", "price_per_liter", "full_tank"]


def row(n=2, **kw):
    base = {"plate": "abc 1234", "date": "2026-11-20", "odometer_km": "1000", "liters": "40",
            "price_per_liter": "60", "full_tank": "yes", "_row": n}
    base.update(kw)
    return base


class TestStageBase(unittest.TestCase):
    def test_base_process_is_abstract(self):
        with self.assertRaises(NotImplementedError):
            PipelineStage().process([])

    def test_run_catches_failure(self):
        class Boom(PipelineStage):
            name = "boom"
            def process(self, records):
                raise RuntimeError("bad")
        result = Boom().run([1])
        self.assertEqual(result.status, "failed")
        self.assertIn("RuntimeError", result.errors[0]["reason"])

    def test_subclasses_share_run_but_override_process(self):
        for stage in (CleanStage(), ProcessStage(), ValidateStage(TODAY)):
            self.assertIsInstance(stage, PipelineStage)
            self.assertIsNot(type(stage).process, PipelineStage.process)


class TestAcquire(unittest.TestCase):
    def test_reads_csv_with_row_numbers(self, ):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.csv")
            with open(path, "w", newline="") as h:
                w = csv.DictWriter(h, fieldnames=FIELDS)
                w.writeheader()
                w.writerow({"plate": "ABC 1234", "date": "2026-11-01", "odometer_km": 1, "liters": 1,
                            "price_per_liter": 50, "full_tank": "yes"})
            result = AcquireStage(path).run([])
            self.assertEqual(result.status, "done")
            self.assertEqual(result.data[0]["_row"], 2)

    def test_missing_file_fails_cleanly(self):
        result = AcquireStage("/no/such/file.csv").run([])
        self.assertEqual(result.status, "failed")
        self.assertIn("Input file not found", result.errors[0]["reason"])
        with self.assertRaises(PipelineError):
            AcquireStage("/no/such/file.csv").process([])

    def test_empty_file_gives_zero_rows(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "empty.csv")
            with open(path, "w") as handle:
                handle.write("plate,date\n")
            self.assertEqual(AcquireStage(path).run([]).records_out, 0)


class TestValidate(unittest.TestCase):
    def run_stage(self, *rows):
        return ValidateStage(TODAY).run(list(rows))

    def test_positive(self):
        result = self.run_stage(row())
        self.assertEqual(result.records_out, 1)
        self.assertEqual(result.data[0]["log_date"], date(2026, 11, 20))

    def test_negative_cases_are_rejected_with_reason(self):
        bad = [row(2, liters=""), row(3, odometer_km="-5"), row(4, price_per_liter="sixty"),
               row(5, date="2027-01-01"), row(6, full_tank="maybe")]
        result = self.run_stage(*bad)
        self.assertEqual(result.records_out, 0)
        self.assertEqual([e["row"] for e in result.errors], [2, 3, 4, 5, 6])
        self.assertIn("missing liters", result.errors[0]["reason"])

    def test_boundary_values(self):
        ok = self.run_stage(row(2, liters="300", price_per_liter="20"), row(3, odometer_km="0"))
        self.assertEqual(ok.records_out, 2)
        over = self.run_stage(row(2, liters="300.5"))
        self.assertEqual(over.records_out, 0)


class TestClean(unittest.TestCase):
    def valid(self, **kw):
        base = {"plate": " abc-1234 ", "log_date": date(2026, 11, 20), "odometer_km": 1000, "liters": 40.0,
                "price_per_liter": 60.0, "full_tank": 1, "_row": 2}
        base.update(kw)
        return base

    def test_positive_normalizes_plate_and_date(self):
        out = CleanStage().run([self.valid()]).data[0]
        self.assertEqual(out["plate_key"], "ABC1234")
        self.assertEqual(out["log_date"], "2026-11-20")

    def test_duplicates_use_a_set(self):
        result = CleanStage().run([self.valid(_row=2), self.valid(_row=3, plate="ABC 1234")])
        self.assertEqual(result.records_out, 1)
        self.assertEqual(result.errors[0]["row"], 3)

    def test_same_odometer_other_plate_is_not_duplicate(self):
        result = CleanStage().run([self.valid(), self.valid(plate="XYZ 9999", _row=3)])
        self.assertEqual(result.records_out, 2)


class TestProcess(unittest.TestCase):
    def clean(self, odo, liters, row_no, plate="ABC 1234"):
        return {"plate": plate, "plate_key": "ABC1234", "log_date": "2026-11-20", "odometer_km": odo,
                "liters": liters, "price_per_liter": 60.0, "full_tank": 1, "_row": row_no}

    def test_positive_cost_and_kmpl(self):
        result = ProcessStage().run([self.clean(1000, 40, 2), self.clean(1400, 50, 3)])
        self.assertEqual(result.data[1]["total_cost"], 3000.0)
        self.assertEqual(result.data[1]["kmpl"], 8.0)

    def test_negative_implausible_efficiency_is_rejected(self):
        result = ProcessStage().run([self.clean(1000, 40, 2), self.clean(1010, 50, 3)])   # 0.2 km/L
        self.assertEqual(result.records_out, 1)
        self.assertIn("implausible", result.errors[0]["reason"])

    def test_boundary_exactly_min_kmpl_is_kept(self):
        result = ProcessStage().run([self.clean(1000, 40, 2), self.clean(1100, 50, 3)])   # 2.0 km/L
        self.assertEqual(result.records_out, 2)


class TestFullPipeline(unittest.TestCase):
    def setUp(self):
        self.app, self.tmp = make_app()
        self.addCleanup(self.tmp.cleanup)
        self.conn = connect(self.app.config["DATABASE"])
        self.addCleanup(self.conn.close)

    def test_run_stores_good_rows_and_rejects_bad_ones(self):
        before = self.conn.execute("SELECT COUNT(*) FROM fuel_logs").fetchone()[0]
        summary = run_pipeline(self.conn, self.app.config["IMPORT_CSV"], TODAY)
        self.assertEqual(summary["status"], "done")
        self.assertEqual([s["stage"] for s in summary["stages"]], ["acquire", "validate", "clean", "process", "store"])
        stored = summary["stages"][-1]["records_out"]
        after = self.conn.execute("SELECT COUNT(*) FROM fuel_logs").fetchone()[0]
        self.assertEqual(after - before, stored)
        self.assertGreater(summary["stages"][1]["rejected"], 0)          # validate rejected bad rows

    def test_second_run_rejects_everything_as_already_stored(self):
        run_pipeline(self.conn, self.app.config["IMPORT_CSV"], TODAY)
        second = run_pipeline(self.conn, self.app.config["IMPORT_CSV"], TODAY)
        self.assertEqual(second["stages"][-1]["records_out"], 0)

    def test_failed_acquire_stops_pipeline_and_is_logged(self):
        summary = run_pipeline(self.conn, "/missing.csv", TODAY)
        self.assertEqual(summary["status"], "failed")
        self.assertEqual(len(summary["stages"]), 1)
        self.assertEqual(last_run(self.conn)["status"], "failed")

    def test_last_run_has_per_stage_details(self):
        self.assertIsNone(last_run(self.conn))
        run_pipeline(self.conn, self.app.config["IMPORT_CSV"], TODAY)
        info = last_run(self.conn)
        self.assertEqual(len(info["stages"]), 5)
        self.assertIn("reason", info["stages"][1]["errors"][0])

    def test_store_rejects_unknown_plate(self):
        stage = StoreStage(self.conn)
        rec = {"plate": "ZZZ 0000", "plate_key": "ZZZ0000", "log_date": "2026-11-25", "odometer_km": 5, "liters": 10,
               "price_per_liter": 60, "total_cost": 600, "full_tank": 1, "_row": 9}
        result = stage.run([rec])
        self.assertEqual(result.records_out, 0)
        self.assertIn("unknown plate", result.errors[0]["reason"])

    def test_store_rejects_odometer_going_backwards(self):
        vehicle = repo.list_vehicles(self.conn)[0]
        rec = {"plate": vehicle["plate"], "plate_key": vehicle["plate"].replace(" ", ""), "log_date": "2026-12-01",
               "odometer_km": 10, "liters": 10, "price_per_liter": 60, "total_cost": 600, "full_tank": 1, "_row": 4}
        result = StoreStage(self.conn).run([rec])
        self.assertEqual(result.records_out, 0)
        self.assertIn("Odometer must be higher", result.errors[0]["reason"])


if __name__ == "__main__":
    unittest.main()
