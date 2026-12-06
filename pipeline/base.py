"""Base class for pipeline stages (inheritance + polymorphism).

Subclasses override process(). run() is shared: it times the stage, catches
failures and returns a StageResult with records in, records out and rejects.
"""
import time
from dataclasses import asdict, dataclass, field


@dataclass
class StageResult:
    stage: str
    status: str
    records_in: int
    records_out: int
    seconds: float
    errors: list = field(default_factory=list)
    data: list = field(default_factory=list, repr=False)

    def summary(self):
        info = asdict(self)
        info.pop("data")
        info["rejected"] = len(self.errors)
        return info


class PipelineStage:
    name = "stage"

    def __init__(self):
        self.errors = []   # rejected rows: {"row": n, "reason": "..."}

    def reject(self, row_number, reason):
        self.errors.append({"row": row_number, "reason": reason})

    def process(self, records):
        raise NotImplementedError("Each stage must implement process()")

    def run(self, records):
        started = time.perf_counter()
        self.errors = []
        records = list(records or [])
        try:
            output = self.process(records)
            status = "done"
        except Exception as exc:  # a failed stage must not crash the whole system
            output = []
            status = "failed"
            self.reject(0, f"{type(exc).__name__}: {exc}")
        return StageResult(self.name, status, len(records), len(output),
                           round(time.perf_counter() - started, 4), list(self.errors), output)
