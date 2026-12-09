# Roadmap: next features

Each step is small, has its own tests, and can be its own commit. Run `python -m pytest tests -q` after every step.

## Step 1: Role-based access (DONE)
- Public sign-up only creates fleet owners. Owners create driver and mechanic accounts on the Team page (`POST /api/users`).
- Drivers see only the vehicles assigned to them (vehicles, fuel logs, tasks, records, alerts).
- Mechanics see all vehicles and maintenance, but no fuel logs, reports or pipeline.
- Reports, pipeline, compare and team pages are owner-only.
- The menu hides pages the role cannot open; the server also blocks them (redirect for pages, 403 for the API).
- Rules live in one table: `services/access.py`.

## Step 2: Expense categories
- Add a `category` column to fuel logs (always `Fuel`) and reuse maintenance categories (Oil, Filters, Brakes, Tires) plus new ones (Registration, Insurance, Parking and tolls, Other).
- New table `expenses (id, vehicle_id, category, description, amount, expense_date, created_by)` for non-fuel, non-maintenance costs.
- `GET /api/vehicles/<id>/expenses?category=` returns one merged, sorted list (fuel + maintenance + other) with a `category` and `amount` on every row.
- Totals per category per vehicle for the report page.

## Step 3: Pagination
- Shared helper returning `{items, total, page, per_page}`; `limit`/`offset` already exist in `limit_offset()`.
- Apply to fuel logs, maintenance records, expenses and users.
- Table footer with Previous / Next and "Showing 1-20 of 134".

## Step 4: Automatic plate number
- Keep the plate field optional on the vehicle form. When empty, generate the next free `ABC 1234` style plate (three letters + four digits) that passes `PLATE_PATTERN` and the UNIQUE check.
- Put the generator in `models/vehicle.py` (`next_plate(existing_keys)`), unit test it for uniqueness.

## Step 5: QR code per vehicle
- Add `qrcode[pil]` to `requirements.txt`.
- `GET /api/vehicles/<id>/qr.png` (owner) returns a QR that encodes `<base URL>/v/<token>`.
- Store a random `qr_token` per vehicle (not the plain id, so people cannot guess other vehicles).
- `GET /v/<token>` is a page that shows the vehicle, its expenses by category with prices, and total cost. Scanning requires login; owner sees all, a driver sees only their vehicle.
- Printable sticker page with plate + QR.

## Step 6: Vehicle rental with pricing
- Add `daily_rate` to vehicles (owner sets it).
- New table `rentals (id, vehicle_id, renter_name, renter_contact, start_date, end_date, daily_rate, total_price, status, created_by)`; status is `booked`, `active`, `returned` or `cancelled`.
- Validation: end date not before start date, no overlapping rentals for the same vehicle, vehicle not already rented.
- `total_price = days * daily_rate` (inclusive days), calculated on the server.
- Owner creates and cancels rentals; driver can see rentals of their own vehicle; mechanic cannot see rental prices.
- Rental income shows up beside expenses in the monthly report.
