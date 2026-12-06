"""Run the whole pipeline: python -m pipeline.run [path/to/file.csv]"""
import json
import os
import sys
import time
import uuid
from datetime import date, datetime

from db import connect, init_db
from pipeline.acquire import AcquireStage
from pipeline.clean import CleanStage
from pipeline.process import ProcessStage
from pipeline.store import StoreStage
from pipeline.validate import ValidateStage

DEFAULT_CSV = os.path.join("data", "raw", "fuel_import.csv")


def build_stages(conn, csv_path, today=None):
    return [AcquireStage(csv_path), ValidateStage(today), CleanStage(), ProcessStage(), StoreStage(conn)]


def save_run_log(conn, run_id, results):
    run_at = datetime.now().isoformat(timespec="seconds")
    for r in results:
        conn.execute(
            "INSERT INTO pipeline_runs (run_id, run_at, stage, status, records_in, records_out, "
            "rejected, seconds, details) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, run_at, r.stage, r.status, r.records_in, r.records_out,
             len(r.errors), r.seconds, json.dumps(r.errors[:50])),
        )
    conn.commit()


def run_pipeline(conn, csv_path=DEFAULT_CSV, today=None):
    run_id = uuid.uuid4().hex[:8]
    results = []
    records = []
    status = "done"
    try:
        for stage in build_stages(conn, csv_path, today):
            result = stage.run(records)
            results.append(result)
            if result.status == "failed":
                status = "failed"
                break
            records = result.data
    finally:
        save_run_log(conn, run_id, results)   # the log is saved even if a stage crashes
    return {"run_id": run_id, "status": status, "stages": [r.summary() for r in results]}


def last_run(conn):
    row = conn.execute("SELECT run_id FROM pipeline_runs ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        return None
    stages = conn.execute(
        "SELECT stage, status, records_in, records_out, rejected, seconds, details, run_at "
        "FROM pipeline_runs WHERE run_id = ? ORDER BY id", (row["run_id"],)).fetchall()
    out = [dict(s) for s in stages]
    for s in out:
        s["errors"] = json.loads(s.pop("details"))
    failed = any(s["status"] == "failed" for s in out)
    return {"run_id": row["run_id"], "run_at": out[0]["run_at"],
            "status": "failed" if failed else "done", "stages": out}


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    path = argv[0] if argv else DEFAULT_CSV
    db_path = os.getenv("DATABASE_PATH", "fleet.db")
    init_db(db_path)
    conn = connect(db_path)
    try:
        started = time.perf_counter()
        summary = run_pipeline(conn, path)
    finally:
        conn.close()
    print(f"Pipeline run {summary['run_id']}: {summary['status']} "
          f"({round(time.perf_counter() - started, 2)}s)")
    print(f"{'stage':10} {'status':8} {'in':>5} {'out':>5} {'rejected':>9}")
    for s in summary["stages"]:
        print(f"{s['stage']:10} {s['status']:8} {s['records_in']:>5} {s['records_out']:>5} {s['rejected']:>9}")
    return 0 if summary["status"] == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
