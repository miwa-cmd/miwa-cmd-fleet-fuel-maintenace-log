"""Stage 1: read the fuel import CSV (file input)."""
import csv

from exceptions import PipelineError
from pipeline.base import PipelineStage


class AcquireStage(PipelineStage):
    name = "acquire"

    def __init__(self, path):
        super().__init__()
        self.path = path

    def process(self, records):
        try:
            with open(self.path, newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
        except FileNotFoundError as exc:
            raise PipelineError(f"Input file not found: {self.path}") from exc
        except (csv.Error, UnicodeDecodeError) as exc:
            raise PipelineError(f"Input file could not be read: {exc}") from exc
        else:
            for number, row in enumerate(rows, start=2):  # line 1 is the header
                row["_row"] = number
        return rows
