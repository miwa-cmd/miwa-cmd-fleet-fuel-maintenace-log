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

**Intended users:** fleet owners (manage everything), drivers (log fuel on their own vehicle), mechanics (log services) and renters (book a vehicle).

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

### Roles, QR codes and rentals
Every role has its own menu and its own data. This is enforced by the server (`services/access.py`), so hiding a link is never the only protection.

| | Owner | Driver | Mechanic | Renter |
| --- | --- | --- | --- | --- |
| Vehicles | all, add/edit/delete, set rental rate | only the ones assigned to them | all, read only, no fuel money | rentable ones only: plate, model, price |
| Fuel logs | all | own vehicle only | no | no |
| Maintenance | all | due alerts of own vehicle, reports problems | all, can log services | no |
| Problem requests | answers them | reports on own vehicle, can cancel own open request | answers them (start, done, decline with a reason) | no |
| Expenses on a vehicle's QR page | everything | fuel only | maintenance only | no |
| Rentals | confirm, reject, complete, walk-in bookings | no | no | request and cancel own bookings |
| Payments page, cash payments | yes | no | no | pays own bookings with GCash (demo) |
| Reports, pipeline, users, QR labels | yes | no | no | no |

Accounts: public sign-up creates **renter** accounts only. The owner creates drivers, mechanics and other owners on the Users page.

**QR code per vehicle.** The owner prints stickers from *QR labels* (or `GET /api/vehicles/:id/qr.png`). A code holds a link such as `https://your-site/q/Xk3...` with a random token, so plates cannot be guessed. Scanning it opens that vehicle's page:
- anyone: big plate, rental price per day, dates already booked
- signed-in staff: expenses of that vehicle with category chips (Fuel, Oil, Brakes ...), totals, paging, and quick forms (driver adds fuel, mechanic logs a service) where the plate is already filled in
- signed-in renter: a booking form with a live price

**Plate numbers.** Typing a plate formats it (`abc1234` becomes `ABC 1234`) and the same plate typed two ways counts as a duplicate. Leave it blank for a new unit and it gets a temporary `NEW 0001`.

**Rentals.** Price is days x daily rate, counting the first and last day (10 to 12 Dec = 3 days). The price is saved with the booking, so later rate changes do not alter it. Only confirmed rentals block dates. Flow: pending, then confirmed or rejected, then completed or cancelled.

**Making vehicles available to rent.** A vehicle only shows up for renters when it has a rate per day. On an existing database run `python -m scripts.make_rentable`: it gives a rate to every vehicle that has none (jeepney 3,000, van 3,500 per day) and adds four sample vehicles, RNT 1001 to RNT 1004. It is safe to run again, and vehicles that already have a rate are never changed. You can also do this in the app under *Vehicles, Rental rates*.

**Payments (demo only), in parts.** A renter can pay a booking in parts. The first payment must be a down payment of at least 30% (or the full amount); after that any amount from 100 pesos, or whatever is left. The owner can record any cash amount. Each booking shows what was paid and what is left, status *partial* until it is fully paid, and every payment has its own receipt that shows the balance left. Cancelling a booking refunds every part.

There are two ways to pay with GCash, both simulated. **QR:** the checkout shows a QR code, the renter scans it with a phone, a practice GCash page opens (not the real app, labelled as practice) and any 4 digit PIN approves it; the checkout page notices the payment by itself within a few seconds. If the phone cannot reach the computer, a button opens the same practice page on the computer. The code works once and expires after 15 minutes. **Number:** the renter types a mobile number and the 6 digit code that the demo shows on screen. In both ways, a PIN or number ending in `0000` pretends there is not enough balance.

**QR for every role (demo only).** An online booking can only be paid after the owner confirms it: while it is pending the renter can only wait or cancel, and paying (QR, number or cash) returns `409`. A walk-in the owner enters starts as confirmed, so it can be paid right away. A renter may pay in parts (first payment at least 30%, or the full amount), but the booking must be paid in full before the owner can mark it returned (`409` with the balance left). Money already paid goes back (refunded) if a confirmed booking is later cancelled. The practice GCash page shows a pretend wallet balance, the amount, a countdown, a PIN step and a success screen with a reference and the new balance. The owner can press *Collect by QR* on a booking and the customer pays it at the counter. A mechanic can make a *bill* in Maintenance, Bills: the owner pays it with a QR code, and a paid bill is saved as a service record, so the cost shows up in that vehicle's expenses by itself. A QR code that was used, declined, replaced or expired is kept and says *this code is no longer valid* (410); only a code that never existed says *not found* (404).

**Payments (demo only).** After the owner confirms a booking, the renter taps *Pay with GCash*. The checkout is a simulation and is labelled as one on every screen: the renter enters a mobile number, the server makes a 6 digit code (real GCash would SMS it, the demo shows it on screen), and the renter types it back to pay. A number ending in `0000` pretends to have too little balance, and three wrong codes cancel the attempt. No GCash logo, account or money is used. Only the last 4 digits of the number are stored, the code is stored as a hash, and the amount always comes from the booking on the server. The owner can record a cash payment (walk-ins), sees every payment on the *Payments* page, and a paid booking that is cancelled is marked refunded. Each payment has a printable receipt.

**Look and feel.** Each role has its own line colour, like a transit line: owner blue, driver green, mechanic orange, renter violet. The colour fills the side menu and the buttons, so you can tell at a glance which account you are in. On the login page, choosing who you are fills in the test account and turns the page that colour. Yellow is used for one thing only, the number plate on the QR page and the stickers. The font is Atkinson Hyperlegible Next, designed so letters like O and 0 or 1 and l cannot be mistaken, which matters for plates, odometers and codes (its zero has a slash). On phones the side menu becomes a drawer, and the expense list turns into stacked rows instead of a table that scrolls sideways. Fonts and icons (Lucide, ISC licence) are bundled, so nothing is loaded from the internet.

**A design for each kind of person.** Every role has its own layout, not only its own colour:
- **Owner** (blue): a side menu and dense tables, with a to-do list and this month's money on the dashboard.
- **Renter** (violet): a storefront. A top bar, a big search, vehicle cards with the plate and price, and *My bookings* as cards with a progress line (Requested, Confirmed, Paid, Returned) and a clear note on what happens next.
- **Driver** (green): a phone app. Big touch targets, a tab bar at the bottom, and a home screen with one card per vehicle: its plate, what is due, and two big buttons, *Add fuel* and *Report a problem*.
- **Mechanic** (orange): a workshop board. A dark top bar, square corners, and lanes of jobs (New requests, In progress, Overdue, Due soon) where *Start*, *Mark done* and *Decline* work right on the card.

**To do list and menu counts.** The dashboard opens with what needs the person's action, by role: the owner sees booking requests waiting, confirmed bookings not yet paid, problem reports and overdue jobs; the mechanic sees problem reports and jobs; the driver sees overdue jobs on their own vehicles. The same numbers show as small counts beside *Rentals*, *Maintenance* and *Rent a vehicle* in the menu (`GET /api/summary`). The owner's dashboard also shows what was spent and what rent was collected this month.

**Search, toasts and export.** Vehicle lists have a search box (plate or model, spaces ignored, so `abc1234` finds `ABC 1234`). Confirmations appear as short toasts so they are seen even when the form is on another tab. The owner can download payments as CSV, and anyone who can see a vehicle's expenses can download them as CSV (same role limits). Text that starts with `=`, `+`, `-` or `@` is made plain text so a spreadsheet never runs it as a formula.

**Maintenance requests.** A driver who notices a problem (soft brakes, strange noise) opens *Maintenance > Report a problem*, picks how urgent it is and describes it. The mechanic and owner see it on the Dashboard and in *Maintenance > Requests*, urgent ones first, and move it from open to in progress to done, or decline it with a reason the driver can read. A vehicle can have at most 5 waiting requests.

**Layout.** Pages are split into tabs so nobody scrolls through everything at once: Maintenance has Due alerts, Requests, Log a service, Schedules and Service history; Fuel has Fuel logs, Add fuel log and Route check; Vehicles, Rentals, Users and Dashboard are split the same way. The `#` in the address opens a tab directly, for example `/vehicles#rates`.

**Rental rates.** A vehicle only shows up for booking when it has a rate per day. After upgrading an older database every vehicle starts at 0, so open *Vehicles > Rental rates* and set a starting rate per vehicle type in one step. Vehicles that already have a rate are not changed.

**Paging.** List endpoints take `limit` and `offset` and send the full row count in the `X-Total-Count` header.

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
All responses are JSON. Errors always look like `{"error": "message"}`. Login uses a session cookie. Roles: **O** owner, **D** driver, **M** mechanic, **R** renter, **staff** = O, D, M. List endpoints accept `limit` and `offset` and return `X-Total-Count`.

| Method | Path | Description | Request body | Sample response | Role |
| --- | --- | --- | --- | --- | --- |
| POST | `/api/register` | Create a renter account and log in (other roles get 403) | `username, full_name, password` | `201 {"id":81,"username":"ana_01","role":"renter"}` | public |
| POST | `/api/login` | Log in | `username, password` | `200 {"id":1,"role":"owner"}` | public |
| POST | `/api/logout` | Log out | none | `204` | any |
| GET | `/api/me` | Current user | none | `{"username":"owner01","role":"owner"}` | any |
| GET | `/api/health` | Health check | none | `{"status":"ok"}` | public |
| GET | `/api/vehicles` | Vehicles with km/L, cost per km, rating | none | `[{"plate":"ABC 1234","avg_km_per_liter":8.43,"rating":"fair"}]` (drivers: own vehicles; mechanics: no money fields) | staff |
| GET | `/api/vehicles/:id` | One vehicle | none | `{"id":1,"plate":"ABC 1234"}` | staff (D: own) |
| POST | `/api/vehicles` | Add vehicle | `plate?, kind, make_model, year, odometer_km, daily_rate?, driver_id?` (blank plate = `NEW 0001`) | `201 {...}` | O |
| PUT | `/api/vehicles/:id` | Edit vehicle | same as POST | `200 {...}` | O |
| DELETE | `/api/vehicles/:id` | Delete vehicle and its logs | none | `204` | O |
| GET | `/api/vehicles/:id/efficiency` | km/L and cost per km per fill-up | none | `{"summary":{"avg_km_per_liter":8.43},"segments":[...]}` | O, D (own) |
| GET | `/api/vehicles/:id/expenses?category=&month=&limit=&offset=` | Fuel + maintenance spending, category totals, paging | none | `{"items":[...],"total":15,"amount":63734.96,"by_category":[...]}` | O all, D fuel, M maintenance |
| GET | `/api/vehicles/:id/qr.svg` and `/qr.png` | QR code image for the sticker | none | image | O |
| GET | `/api/fuel-logs?vehicle_id=&limit=&offset=` | List fuel logs | none | `[{"log_date":"2026-11-20","liters":40.0}]` | O, D (own) |
| GET | `/api/fuel-logs/:id` | One fuel log | none | `{...}` | O, D (own) |
| POST | `/api/fuel-logs` | Add fuel log (odometer must fit the sequence) | `vehicle_id, log_date, odometer_km, liters, price_per_liter, full_tank` | `201 {"total_cost":2400.0}` | O, D (own) |
| PUT | `/api/fuel-logs/:id` | Edit fuel log | same without `vehicle_id` | `200 {...}` | O, D (own) |
| DELETE | `/api/fuel-logs/:id` | Delete fuel log | none | `204` | O |
| GET | `/api/maintenance/tasks` | Schedules | none | `[{"name":"Oil change","interval_km":3000}]` | O, M |
| POST | `/api/maintenance/tasks` | Add schedule (km, days or both) | `vehicle_id, name, category, interval_km?, interval_days?, last_done_km?, last_done_date?` | `201 {...}` | O, M |
| GET | `/api/summary` | What needs this person's attention (to-do list and menu counts) | none | `{"role":"owner","pending_rentals":2,"open_requests":1,"overdue_jobs":22}` | any |
| GET | `/api/vehicles?q=` | Search plate or model (also on `/api/rentable-vehicles`) | none | `[{"plate":"ABC 1234"}]` | staff |
| GET | `/api/vehicles/:id/expenses.csv` | Download the expense list | none | CSV file | same as the list |
| GET | `/api/payments.csv` | Download all payments | none | CSV file | O |
| GET | `/api/maintenance/requests?status=` | Problems reported by drivers (a driver sees own vehicles only) | none | `[{"plate":"ABC 1234","description":"Brake pedal feels soft","urgency":"normal","status":"open"}]` | staff (D: own) |
| POST | `/api/maintenance/requests` | Report a problem | `vehicle_id, description, urgency?` | `201 {...}` | D (own vehicle), O |
| PATCH | `/api/maintenance/requests/:id` | Answer or cancel a request | `status, response?` (response required to decline) | `200 {...}` | O, M (D: cancel own open) |
| POST | `/api/vehicles/rates` | Set a rate for every vehicle of a type that has none | `jeepney?, van?` | `{"updated":24}` | O |
| GET | `/api/maintenance/alerts?state=` | Due alerts; `state` = attention, overdue, due_soon, ok | none | `[{"plate":"ABC 1234","state":"overdue","remaining_km":-120}]` | staff (D: own) |
| GET | `/api/maintenance/records` | Service history | none | `[{"description":"Oil change","cost":2500.0}]` | O, M |
| POST | `/api/maintenance/records` | Log a service (resets the schedule) | `vehicle_id, task_id?, category, description, service_date, odometer_km, cost` | `201 {...}` | O, M |
| DELETE | `/api/maintenance/records/:id` | Delete a record | none | `204` | O |
| GET | `/api/reports/monthly?month=2026-11` | Monthly expense report | none | `{"totals":{"all_in_cost_per_km":8.2},"vehicles":[...],"categories":{...}}` | O |
| GET | `/api/reports/monthly.png?month=` | Matplotlib chart | none | PNG image | O |
| GET | `/api/pipeline/last` | Last pipeline run per stage | none | `{"status":"done","stages":[...]}` | O |
| POST | `/api/pipeline/run` | Run the pipeline now | none | `201 {"stages":[...]}` | O |
| GET | `/api/route-distance?lat1=&lon1=&lat2=&lon2=` | OSRM road distance | none | `{"distance_km":18.4}` | O, D |
| GET | `/api/users?role=` | List accounts | none | `[{"id":2,"username":"owner02","role":"owner"}]` | O |
| POST | `/api/users` | Create an account of any role | `username, full_name, role, password` | `201 {...}` | O |
| DELETE | `/api/users/:id` | Delete an account (not your own) | none | `204` | O |
| GET | `/api/rentable-vehicles` | Vehicles with a rental rate (no internal data) | none | `[{"plate":"ABC 1234","daily_rate":3200.0}]` | O, R |
| POST | `/api/rentals/:id/payments` | Renter: start a GCash demo payment (returns `demo_otp`). Owner: `method: cash` records cash | `method, mobile, amount?` (GCash by number; `amount` may be a part payment) | `201 {"id":7,"status":"pending","demo_otp":"482913"}` | R (own), O (cash) |
| POST | `/api/rentals/:id/payments` with `channel: "qr"` | Start a QR payment. Returns `qr_url`, the link inside the QR code | `method: "gcash", channel: "qr", amount?` | `201 {"id":9,"status":"pending","qr_url":"https://.../gcash/Xk3..."}` | R (own) |
| POST | `/api/bills` | Mechanic: bill the owner for a service. Returns `qr_url` | `vehicle_id, category, description, service_date, odometer_km, cost` | `201 {"id":3,"status":"pending","qr_url":"https://.../bill/Xk3..."}` | M |
| GET | `/api/bills` | List bills (a mechanic sees their own), `status` filter | `status?, limit, offset` | `[{"id":3,"amount":2400.0,"status":"pending","qr_active":true}]` | O, M |
| POST | `/api/bills/:id/qr` | New QR code for an unpaid bill (older codes stop working) | none | `201 {"qr_url":"...","expires_at":"..."}` | O, M (own) |
| POST | `/api/bills/:id/cancel` | Cancel an unpaid bill | none | `{"status":"cancelled"}` | O, M (own) |
| POST | `/api/bill-demo/:token/approve` | The practice GCash page pays a bill (any 4 digit PIN, `0000` fails) | `pin` | `{"status":"paid","reference":"BILL-9F2A"}` | none (the code is the key) |
| GET | `/api/payments/:id` | Status of one payment (the checkout page checks this every 2 seconds) | none | `{"status":"paid","amount":3360.0}` | O, R (own) |
| GET | `/api/payments/:id/qr.svg` | The QR image of a waiting payment | none | SVG | R (own) |
| GET | `/gcash/:token` | The practice GCash page the QR opens on the phone (no login, the code is the key) | none | HTML page | public |
| POST | `/api/gcash-demo/:token/approve` | Approve with a 4 digit PIN (0000 fails) | `pin` | `200 {"status":"paid"}` | public |
| POST | `/api/payments/:id/confirm` | Finish the GCash demo payment with the code | `otp` | `200 {"status":"paid","reference":"DEMO-9F3A1C20"}` | R (own) |
| GET | `/api/payments?status=` | Payments (renters see their own) | none | `[{"reference":"DEMO-9F3A1C20","amount":9600.0,"status":"paid"}]` | O, R |
| GET | `/api/payments/summary` | Collected, by GCash, cash, refunded | none | `{"collected":71900.0,"gcash":48700.0}` | O |
| GET | `/api/rentals/quote?vehicle_id=&start_date=&end_date=` | Price and availability | none | `{"days":3,"total":9600.0,"available":true}` | O, R |
| GET | `/api/rentals?status=` | Bookings (renters see their own) | none | `[{"plate":"ABC 1234","status":"pending"}]` | O, R |
| POST | `/api/rentals` | Book. Renter: pending. Owner: confirmed walk-in | `vehicle_id, start_date, end_date, customer_name` (owner only) | `201 {...}` | O, R |
| PATCH | `/api/rentals/:id` | Change status (confirmed, rejected, completed, cancelled) | `status` | `200 {...}` | O, R (cancel own pending) |

Status codes used: 200, 201, 204, 400 (validation), 401 (not logged in), 403 (wrong role), 404, 409 (duplicate plate, bad odometer order, dates already booked), 502 (external API down), 500.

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
| `PUBLIC_BASE_URL` | address printed inside QR codes. Needed on your own computer, because a phone cannot open `127.0.0.1`. On Render it falls back to `RENDER_EXTERNAL_URL` | `https://fleet.onrender.com` |

Copy `.env.example` to `.env`. `.env` is ignored by Git.

## 12. Database setup and sample data
Tables: `users`, `vehicles`, `fuel_logs`, `maintenance_tasks`, `maintenance_records`, `maintenance_requests`, `rentals`, `payments`, `pipeline_runs` (schema in `db.py`). An older `fleet.db` is upgraded automatically on start (`db.migrate`): new columns are added, every vehicle gets a QR token, and the `renter` role is allowed.

```mermaid
erDiagram
  users ||--o{ vehicles : "owner / driver"
  vehicles ||--o{ fuel_logs : has
  vehicles ||--o{ maintenance_tasks : has
  vehicles ||--o{ maintenance_records : has
  maintenance_tasks ||--o{ maintenance_records : "resets"
  vehicles ||--o{ rentals : "rented as"
  vehicles ||--o{ maintenance_requests : "reported on"
  users ||--o{ rentals : "books"
  rentals ||--o{ payments : "paid by"
```
Seed: `python -m scripts.seed --reset` (made-up names, hashed passwords). The app also seeds itself when the database is empty, because free hosts reset SQLite files.

| Role | Sample users | | Main table | Records |
| --- | --- | --- | --- | --- |
| owner | 20 | | vehicles | 24 |
| driver | 20 | | fuel_logs | about 265 |
| mechanic | 20 | | maintenance_tasks | 72 |
| renter | 20 | | maintenance_records | 72 |
| | | | rentals | 8 |
| | | | payments | 6 |
| | | | maintenance_requests | 4 |

`data/raw/fuel_import.csv` has 32 rows, including deliberately bad ones for the pipeline to reject.

**Test accounts (demo only):** `owner01`, `driver01`, `mechanic01`, `renter01` (and `owner02` to `owner20`, etc.), password `demo12345`.

## 13. Testing
```bash
python -m unittest discover -s tests -v 2> docs/test-results.txt
```
272 tests cover: role access for every role, QR pages and images, the expense list, plate formatting, rental pricing and availability, demo payments, part payments, the QR flow and refunds, driver requests, per-role page layout, the to-do summary, search, CSV export, fonts and icons, the database upgrade, and arithmetic and efficiency edge cases, vehicle subclasses and overridden methods, maintenance status boundaries, maintenance record validation, recursion, validation, every pipeline stage (positive, negative, boundary), every custom exception, API endpoints with the Flask test client (status codes, JSON, roles), and the OSRM service with `unittest.mock.patch` (success, cache, timeout, bad route). Output saved in `docs/test-results.txt`.

![Test run: Ran 272 tests, OK](docs/screenshots/tests.png)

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