# Fleet Fuel & Maintenance Log (CS-17)

Know the real fuel cost per kilometer of every jeepney and delivery van, and never miss a maintenance date again.

**Live URL:** https://fleet-fuel-maintenance-log-oasa.onrender.com · **Architecture page:** `/architecture` · **Course:** ELEC4 (Python), PSU BSIT IV, SY 2026-2027

---

## 1. Project title, description and live URL
See above. Test logins are in section 12.

## 2. Problem statement, objectives and intended users
**Problem.** Jeepney and delivery van operators do not know their real fuel cost per kilometer or when each vehicle is due for maintenance. Fuel receipts and service dates live in notebooks and memory.

**Objectives**
1. Keep a record for every vehicle and a fuel log with odometer readings.
2. Compute fuel efficiency (km per liter) and fuel cost per km, full tank to full tank.
3. Keep a maintenance schedule by mileage, date or both, and show what is overdue or due soon.
4. Produce a monthly expense report (fuel + maintenance) with an all-in cost per km.
5. Check imported fuel data through a documented processing pipeline.

**Intended users:** fleet owners (manage everything), drivers (log fuel), mechanics (log services).

## 3. Features (with screenshots)
| Feature | Screenshot |
| --- | --- |
| Dashboard: fleet km/L, fuel cost per km, overdue jobs | ![Dashboard](docs/screenshots/dashboard.png) |
| Vehicles: add, edit, delete, efficiency rating per vehicle type | ![Vehicles](docs/screenshots/vehicles.png) |
| Fuel log with odometer checks, edit and delete | ![Fuel log](docs/screenshots/fuel.png) |
| Maintenance alerts (overdue / due soon) and service history | ![Maintenance](docs/screenshots/maintenance.png) |
| Monthly expense report with Matplotlib chart and category tree | ![Monthly report](docs/screenshots/report.png) |
| Pipeline page with last-run status per stage | ![Pipeline](docs/screenshots/pipeline.png) |
| Route distance check (OSRM). API only: it returns JSON and has no form in the UI | ![Route check](docs/screenshots/route.png) |

## 4. Tech stack
- **Language/runtime:** Python 3.11 or newer (developed on 3.12)
- **Framework:** Flask 3.1 · **Database:** SQLite · **Charts:** Matplotlib · **Frontend:** Jinja templates, plain CSS and JavaScript, Mermaid (CDN)
- **Testing:** `unittest` · **Hosting:** Render (free web service) with gunicorn
- **Installed modules** (match `requirements.txt`; check with `pip list`):

| Module | Version | Used for |
| --- | --- | --- |
| Flask | 3.1.3 | web app and REST API |
| Werkzeug | 3.1.9 | password hashing |
| requests | 2.34.2 | OSRM API calls |
| matplotlib | 3.11.2 | monthly chart |
| gunicorn | 27.0.1 | production server |
| python-dotenv | 1.2.4 | loads `.env` |

## 5. System architecture
Open `/architecture` in the running system or `docs/architecture.html` in the repo.

```mermaid
flowchart TB
  U[Owner / Driver / Mechanic] -->|HTTPS| R[Render + gunicorn]
  R --> F[Jinja pages + app.js]
  F -->|JSON /api| B[Flask: app.py]
  B --> S[services/ and models/]
  S -->|SQL ? placeholders| D[(SQLite)]
  S -->|HTTPS, 5 s timeout| O[OSRM route API]
  P[pipeline/] --> D
```

## 6. Pipeline
Full diagram and stage table: [`docs/pipeline.md`](docs/pipeline.md).

```mermaid
flowchart LR
  A[Acquire: data/raw/fuel_import.csv] --> B[Validate]
  B -->|valid| C[Clean]
  B -->|invalid| X[Rejected rows with reason]
  C --> D[Process: cost + km per liter]
  D --> E[Store: SQLite]
  E --> F[REST API /api]
  F --> G[Dashboard + report]
```

| Stage | Input → Output |
| --- | --- |
| Acquire (`pipeline/acquire.py`) | CSV path → row dicts |
| Validate (`pipeline/validate.py`) | rows → typed rows; rejects missing, non-numeric, negative, out-of-range, future dates |
| Clean (`pipeline/clean.py`) | typed rows → normalized plates and dates; duplicates dropped with a set |
| Process (`pipeline/process.py`) | clean rows → total cost and km/L; rejects implausible efficiency |
| Store (`pipeline/store.py`) | processed rows → `fuel_logs`; rejects unknown plates and odometer conflicts |
| Serve and visualize | database → JSON API, chart, Pipeline page |

Run: `python -m pipeline.run`. Each stage logs records in, records out and rejects in the `pipeline_runs` table.

## 7. Course topics map
| Topic | File and function |
| --- | --- |
| Variables, data types, comments, arithmetic (`+ - * / // % **`) | `services/calculations.py`: `km_per_liter` (`/`), `cost_per_km`, `peso` (`**`), `next_service_milestone` (`//`, `*`), `km_into_cycle` (`%`) |
| Input | `scripts/quick_efficiency.py`: `ask_number` (`input()`); web input in `app.py`: `payload()` |
| Strings and string methods | `services/validation.py`: `get_text` (`strip`), `validate_vehicle` (`upper`, `lower`), `models/vehicle.py`: `plate_key` |
| Selection (if / elif / else) | `models/maintenance.py`: `MaintenanceTask.status`; `models/vehicle.py`: `efficiency_rating` |
| Loops (`while`, `for`, `break`, `continue`) | `services/calculations.py`: `compute_efficiency` (`for`, `continue`); `services/validation.py`: `parse_date` (`for`, `break`); `scripts/quick_efficiency.py`: `ask_number` (`while`, `break`, `continue`) |
| Lists, tuples, dictionaries | `services/repo.py`: `_rows` (list of dicts); `services/validation.py`: `ROLES`, `DATE_FORMATS` (tuples); `models/maintenance.py`: `CATEGORY_TREE` (dict) |
| Functions and modules | one function or class per pipeline stage in `pipeline/`; code split into `models/`, `services/`, `pipeline/`, `scripts/` |
| Sets | `pipeline/clean.py`: `seen` (duplicate detection); `models/maintenance.py`: `leaf_categories` |
| Exceptions | `exceptions.py` (custom classes); raised in `services/validation.py`, caught in `app.py`: `handle_fleet_error`; `pipeline/acquire.py` (`try/except/else`); `pipeline/run.py`: `run_pipeline` (`try/finally`) |
| File input/output | `pipeline/acquire.py` (reads CSV); `scripts/seed.py`: `write_sample_csv` (writes CSV) |
| Recursion | `models/maintenance.py`: `rollup` and `leaf_categories` walk the expense category tree; base case is a node with no children |
| OOP: classes, objects, instance variables, constructors, access modifiers | `models/vehicle.py`: `Vehicle.__init__` with `_odometer_km` (protected) and `__plate_key` (private); `models/maintenance.py`: `MaintenanceTask` |
| Inheritance and polymorphism | `Vehicle` → `Jeepney`, `DeliveryVan` override `expected_daily_km()` and `describe()`; `PipelineStage` → five stages override `process()` |
| Git and GitHub | this repository (section 17) |

## 8. RESTful API
All responses are JSON. Errors always look like `{"error": "message"}`. Login uses a session cookie. Roles: **O** owner, **D** driver, **M** mechanic, **any** = logged in.

| Method | Path | Description | Request body | Sample response | Role |
| --- | --- | --- | --- | --- | --- |
| POST | `/api/register` | Create account and log in | `username, full_name, role, password` | `201 {"id":61,"username":"ana_01","role":"driver"}` | public |
| POST | `/api/login` | Log in | `username, password` | `200 {"id":1,"role":"owner"}` | public |
| POST | `/api/logout` | Log out | none | `204` | any |
| GET | `/api/me` | Current user | none | `{"username":"owner01","role":"owner"}` | any |
| GET | `/api/health` | Health check | none | `{"status":"ok"}` | public |
| GET | `/api/vehicles` | Vehicles with km/L, cost per km, rating | none | `[{"plate":"ABC 1234","avg_km_per_liter":8.43,"rating":"fair"}]` | any |
| GET | `/api/vehicles/:id` | One vehicle | none | `{"id":1,"plate":"ABC 1234"}` | any |
| POST | `/api/vehicles` | Add vehicle | `plate, kind, make_model, year, odometer_km, driver_id?` | `201 {...}` | O |
| PUT | `/api/vehicles/:id` | Edit vehicle | same as POST | `200 {...}` | O |
| DELETE | `/api/vehicles/:id` | Delete vehicle and its logs | none | `204` | O |
| GET | `/api/vehicles/:id/efficiency` | km/L and cost per km per fill-up | none | `{"summary":{"avg_km_per_liter":8.43},"segments":[...]}` | any |
| GET | `/api/fuel-logs?vehicle_id=&limit=&offset=` | List fuel logs | none | `[{"log_date":"2026-11-20","liters":40.0}]` | any |
| GET | `/api/fuel-logs/:id` | One fuel log | none | `{...}` | any |
| POST | `/api/fuel-logs` | Add fuel log (odometer must fit the sequence) | `vehicle_id, log_date, odometer_km, liters, price_per_liter, full_tank` | `201 {"total_cost":2400.0}` | O, D |
| PUT | `/api/fuel-logs/:id` | Edit fuel log | same without `vehicle_id` | `200 {...}` | O, D |
| DELETE | `/api/fuel-logs/:id` | Delete fuel log | none | `204` | O |
| GET | `/api/maintenance/tasks` | Schedules | none | `[{"name":"Oil change","interval_km":3000}]` | any |
| POST | `/api/maintenance/tasks` | Add schedule (km, days or both) | `vehicle_id, name, category, interval_km?, interval_days?, last_done_km?, last_done_date?` | `201 {...}` | O, M |
| GET | `/api/maintenance/alerts?state=` | Due alerts; `state` = attention, overdue, due_soon, ok | none | `[{"plate":"ABC 1234","state":"overdue","remaining_km":-120}]` | any |
| GET | `/api/maintenance/records` | Service history | none | `[{"description":"Oil change","cost":2500.0}]` | any |
| POST | `/api/maintenance/records` | Log a service (resets the schedule) | `vehicle_id, task_id?, category, description, service_date, odometer_km, cost` | `201 {...}` | O, M |
| DELETE | `/api/maintenance/records/:id` | Delete a record | none | `204` | O |
| GET | `/api/reports/monthly?month=2026-11` | Monthly expense report | none | `{"totals":{"all_in_cost_per_km":8.2},"vehicles":[...],"categories":{...}}` | any |
| GET | `/api/reports/monthly.png?month=` | Matplotlib chart | none | PNG image | any |
| GET | `/api/pipeline/last` | Last pipeline run per stage | none | `{"status":"done","stages":[...]}` | any |
| POST | `/api/pipeline/run` | Run the pipeline now | none | `201 {"stages":[...]}` | O |
| GET | `/api/route-distance?lat1=&lon1=&lat2=&lon2=` | OSRM road distance | none | `{"distance_km":18.4}` | any |

Status codes used: 200, 201, 204, 400 (validation), 401 (not logged in), 403 (wrong role), 404, 409 (duplicate plate or bad odometer order), 502 (external API down), 500.

## 9. External APIs
| API | Link | Purpose | Key |
| --- | --- | --- | --- |
| OSRM route service | https://project-osrm.org/ | Road distance between two points, to compare with odometer distance | No |

Called only from the server (`services/osrm.py`) with a 5 second timeout, a friendly error on failure, and an in-memory cache. Tests replace it with `unittest.mock.patch`. No payment provider is used because the system collects no money.

## 10. Installation and run
```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
pip list                                   # confirm installed modules
python -m unittest discover -s tests -v    # all tests must pass
python -m scripts.seed --reset             # sample data (also written automatically when the DB is empty)
python -m pipeline.run                     # run the processing pipeline
flask --app app run --debug --port 5001    # open http://127.0.0.1:5001
```
Why Flask and not `python -m http.server`: the second only serves files; it cannot run Python logic, the database or the REST API.

## 11. Environment variables
| Variable | Meaning | Example |
| --- | --- | --- |
| `SECRET_KEY` | signs the session cookie (long random string in production) | `change-me` |
| `DATABASE_PATH` | SQLite file path (`/tmp/fleet.db` on Render) | `fleet.db` |
| `DEMO_PASSWORD` | password given to seeded test accounts | `demo12345` |
| `OSRM_BASE_URL` | route service base URL | `https://router.project-osrm.org` |

Copy `.env.example` to `.env`. `.env` is ignored by Git.

## 12. Database setup and sample data
Tables: `users`, `vehicles`, `fuel_logs`, `maintenance_tasks`, `maintenance_records`, `pipeline_runs` (schema in `db.py`).

```mermaid
erDiagram
  users ||--o{ vehicles : "owner / driver"
  vehicles ||--o{ fuel_logs : has
  vehicles ||--o{ maintenance_tasks : has
  vehicles ||--o{ maintenance_records : has
  maintenance_tasks ||--o{ maintenance_records : "resets"
```
Seed: `python -m scripts.seed --reset` (made-up names, hashed passwords). The app also seeds itself when the database is empty, because free hosts reset SQLite files.

| Role | Sample users | | Main table | Records |
| --- | --- | --- | --- | --- |
| owner | 20 | | vehicles | 24 |
| driver | 20 | | fuel_logs | about 265 |
| mechanic | 20 | | maintenance_tasks | 72 |
| | | | maintenance_records | 72 |

`data/raw/fuel_import.csv` has 32 rows, including deliberately bad ones for the pipeline to reject.

**Test accounts (demo only):** `owner01`, `driver01`, `mechanic01` (and `owner02` to `owner20`, etc.), password `demo12345`.

## 13. Testing
```bash
python -m unittest discover -s tests -v 2> docs/test-results.txt
```
135 tests cover: arithmetic and efficiency edge cases, vehicle subclasses and overridden methods, maintenance status boundaries, maintenance record validation, recursion, validation, every pipeline stage (positive, negative, boundary), every custom exception, API endpoints with the Flask test client (status codes, JSON, roles), and the OSRM service with `unittest.mock.patch` (success, cache, timeout, bad route). Output saved in `docs/test-results.txt`.

![Test run: Ran 135 tests, OK](docs/screenshots/tests.png)

## 14. Deployment
Platform: Render free web service, live at https://fleet-fuel-maintenance-log-oasa.onrender.com. `render.yaml` sets build `pip install -r requirements.txt` and start `gunicorn app:app`.
1. Push to GitHub. 2. Render → New → Blueprint (or Web Service) → pick the repo. 3. Check the environment variables from section 11. 4. Open the live URL and test login, fuel log, alerts, report, pipeline and route check.

`SECRET_KEY` is generated by Render, `DATABASE_PATH` is `/tmp/fleet.db`, and `DEMO_PASSWORD` is entered in the Render dashboard (it is marked `sync: false`, so it is not stored in the repository).

Free-tier limits met: the service sleeps after 15 minutes idle (about a minute to wake), so the first request after a quiet period is slow. Responses can also be slow at other times because the free instance has limited CPU, and the route distance check waits for the public OSRM server (5 second timeout, then a friendly error). The SQLite file is not permanent, so the app reseeds sample data when empty.
## 15. AI Slop vs. engineered comparison
**Before** is the first version of the interface, kept as it was on the `ai-slop` branch (`git switch ai-slop`). **After** is the redesigned interface on `main`. The same dashboard page is shown in both, on a 1280 px desktop and a 390 px phone. The in-app **Compare** page (`/compare`) shows the same images and a table.

| | Before (`ai-slop`) | After (`main`) |
| --- | --- | --- |
| Desktop | ![Before, desktop](static/compare/slop-desktop.png) | ![After, desktop](static/compare/final-desktop.png) |
| Phone | ![Before, phone](static/compare/slop-phone.png) | ![After, phone](static/compare/final-phone.png) |

What changed (interface only; the Python code, API and database are the same in both):

- **Phone menu:** the menu wrapped onto three rows and filled half of the screen. It is now one row that swipes sideways.
- **Phone dashboard:** the fifth stat card sat alone under the others. The overdue count is now first and full width, and the other four sit in a 2 x 2 grid.
- **Overdue jobs:** all five stat cards looked the same. The overdue count is now the largest number and is red.
- **Status labels:** tinted text on a tinted background. Now solid fills (white on red, dark on yellow) that are easier to read.
- **Type and colour:** the generic dark theme and system font were replaced by a light signage style (Barlow and Barlow Condensed, bundled in `static/fonts/`, so no internet is needed) with an asphalt, yellow and red palette.

Unit tests: the suite passes before the redesign (`docs/slop-test-results.txt`, 125 tests, OK) and after it (`docs/test-results.txt`, 135 tests, OK). The 10 extra tests were added between the two runs. The redesign touched only `static/style.css` and `templates/base.html`.

## 16. AI usage disclosure
AI tool used: **Claude** (Anthropic), in the Claude chat app. The group ran the app and the tests, took the screenshots, and made the commits and pushes. Claude did not have access to the repository or to GitHub.

| What | How Claude was used | Files |
| --- | --- | --- |
| Git help | Explained why a teammate did not appear as a contributor (the commit email was not linked to a GitHub account) and gave the Git commands for pulling, branching, committing and pushing | none |
| README | Checked the README against the code (API table, seed counts, test count), filled the contributors table and sections 15 and 16, and wrote the instructions for taking screenshots | `README.md` |
| Interface redesign | Wrote the new look (colours, type, dashboard layout, phone menu) after the group asked for a less generic design | `static/style.css`, `templates/base.html` |
| Fonts | Packaged the Barlow and Barlow Condensed fonts from the open-source Fontsource packages (SIL Open Font License) so the app works without internet | `static/fonts/` |
| Compare page | Wrote the before/after wording and the table | `templates/compare.html` |

No other AI tool (such as ChatGPT, GitHub Copilot or Gemini) was used in this project. Claude is the only AI tool used.

## 17. Contributors
| Name | GitHub username | Role / parts built |
| --- | --- | --- |
| Mark Neilson Tol | `miwa-cmd` | Repository owner. Ran the app and the tests, took the screenshots, did the before/after interface comparison (section 15), and merged the pull requests. |
| Jim Mark Montemayor | `montemayorjimmark` | Deployment cleanup (`render.yaml`, `requirements.txt`). |
| Christian James Abalos | `christianabalos` | Wrote the maintenance record validation tests (`tests/test_maintenance_validation.py`, 8 test cases: valid record, zero cost, maximum cost, negative cost, excessive cost, invalid category, future service date, missing description). Pull request #3. |