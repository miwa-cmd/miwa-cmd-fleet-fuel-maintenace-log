# Processing pipeline

```mermaid
flowchart LR
  A[Acquire: data/raw/fuel_import.csv] --> B[Validate]
  B -->|valid| C[Clean: normalize plates and dates, drop duplicates]
  B -->|invalid| X[Rejected rows with reason]
  C --> D[Process: total cost, km per liter]
  D -->|implausible| X
  D --> E[Store: SQLite fuel_logs]
  E -->|bad odometer or unknown plate| X
  E --> F[REST API /api]
  F --> G[Dashboard, monthly report, Pipeline page]
```

| # | Stage | File | Input | Output |
| --- | --- | --- | --- | --- |
| 1 | Acquire | `pipeline/acquire.py` | CSV path | list of row dicts with `_row` numbers |
| 2 | Validate | `pipeline/validate.py` | raw rows | typed rows; bad rows rejected with a reason |
| 3 | Clean | `pipeline/clean.py` | typed rows | normalized rows, duplicates dropped (set) |
| 4 | Process | `pipeline/process.py` | clean rows | rows with `total_cost` and `kmpl`; implausible km/L rejected |
| 5 | Store | `pipeline/store.py` | processed rows | rows inserted in `fuel_logs`; unknown plates and odometer conflicts rejected |
| 6 | Serve and visualize | `app.py`, `services/reports.py` | database | JSON API, Matplotlib chart, Pipeline page |

Every stage extends `PipelineStage` (`pipeline/base.py`) and overrides `process()`. The shared `run()` times the stage and returns a `StageResult` (records in, records out, rejected rows). `pipeline/run.py` runs the stages in order and saves one row per stage in `pipeline_runs`, even when a stage fails.

Run it: `python -m pipeline.run` (or the **Run pipeline now** button on the Pipeline page).
