"""Flask app: pages, REST API under /api, error handling. Run: flask --app app run --debug"""
import os
import sqlite3
from datetime import date, datetime, timedelta, timezone
from functools import wraps

from dotenv import load_dotenv
from flask import (Flask, Response, g, jsonify, redirect, render_template, request,
                   send_from_directory, session, url_for)
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from db import connect, init_db
from exceptions import (AuthError, FleetError, GoneError, NotFoundError, PermissionDenied, ValidationError)
from models.maintenance import maintenance_categories
from models.vehicle import vehicle_from_row
from pipeline import run as pipeline_run
from services import (access, bills, exporting, expenses, issues, osrm, payments, qr, rentals, repo, reports, summary,
                      validation)

load_dotenv()
ROOT = os.path.dirname(os.path.abspath(__file__))
PH_TIME = timezone(timedelta(hours=8))  # the Philippines has no daylight saving, so a fixed offset is enough
STAFF = ("owner", "driver", "mechanic")


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        DATABASE=os.getenv("DATABASE_PATH", "fleet.db"),
        SECRET_KEY=os.getenv("SECRET_KEY", "dev-only-change-me"),
        SESSION_COOKIE_SAMESITE="Lax",
        AUTO_SEED=True,
        TODAY=None,
        PUBLIC_BASE_URL=os.getenv("PUBLIC_BASE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "",
        IMPORT_CSV=os.path.join(ROOT, "data", "raw", "fuel_import.csv"),
    )
    if config:
        app.config.update(config)

    init_db(app.config["DATABASE"])
    if app.config["AUTO_SEED"]:
        from scripts.seed import seed  # free hosts reset SQLite files, so seed when empty
        conn = connect(app.config["DATABASE"])
        try:
            if repo.count_users(conn) == 0:
                seed(conn, csv_path=app.config["IMPORT_CSV"])
        finally:
            conn.close()

    # ---------- helpers ----------
    def db():
        if "db" not in g:
            g.db = connect(app.config["DATABASE"])
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    def today():
        configured = app.config["TODAY"]
        if isinstance(configured, str):
            return date.fromisoformat(configured)
        return configured or datetime.now(PH_TIME).date()  # server clocks run on UTC: use Philippine time

    def current_user():
        if "user" not in g:
            user_id = session.get("user_id")
            g.user = repo.find_user_by_id(db(), user_id) if user_id else None
        return g.user

    def payload():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ValidationError("Request body must be a JSON object")
        return data

    def api_role(*roles):
        def decorator(fn):
            @wraps(fn)
            def wrapper(*args, **kwargs):
                user = current_user()
                if user is None:
                    raise AuthError("Please log in first")
                if roles and user["role"] not in roles:
                    raise PermissionDenied("Your role is not allowed to do this")
                return fn(*args, **kwargs)
            return wrapper
        return decorator

    @app.context_processor
    def asset_helpers():
        def asset(filename):
            """Static file link that changes whenever the file changes, so a browser never shows an old stylesheet or script."""
            try:
                version = int(os.path.getmtime(os.path.join(app.static_folder, filename)))
            except OSError:
                version = 0
            return url_for("static", filename=filename, v=version)
        return {"asset": asset}

    def safe_next(value):
        """Only same-site paths, so a login link cannot send people to another website."""
        if value and value.startswith("/") and not value.startswith("//") and "\\" not in value:
            return value
        return "/"

    def notice(message, status):
        user = current_user()
        return render_template("notice.html", title="Not available", page="notice", user=user, message=message), status

    def page(template, title, name, roles=None, **context):
        user = current_user()
        if user is None:
            return redirect(url_for("login_page"))
        if roles and user["role"] not in roles:
            return notice("Your account type does not have this page.", 403)
        return render_template(template, title=title, page=name, user=user, **context)

    def page_args(default=100, optional=False):
        """(limit, offset). With optional=True no limit means 'everything' (used where old callers expect all rows)."""
        if optional and "limit" not in request.args:
            return None, 0
        limit = validation.get_number(request.args, "limit", "limit", 1, 500, integer=True, required=False) or default
        offset = validation.get_number(request.args, "offset", "offset", 0, 10**7, integer=True, required=False) or 0
        return limit, offset

    def limit_offset():
        return page_args()

    def listing(items, total):
        """JSON list plus the full row count in X-Total-Count, so the page can show 'Page 2 of 5'."""
        response = jsonify(items)
        response.headers["X-Total-Count"] = str(total)
        return response

    def matches(vehicle, text):
        """Search box rule: the text appears in the plate (spaces ignored, so abc1234 finds ABC 1234) or the model."""
        wanted = text.strip().lower()
        if not wanted:
            return True
        return wanted.replace(" ", "") in vehicle["plate"].lower().replace(" ", "") or wanted in vehicle["make_model"].lower()

    def public_base():
        return (app.config["PUBLIC_BASE_URL"] or request.url_root).rstrip("/")

    def optional_id(name):
        return validation.get_number(request.args, name, name, 1, 10**9, integer=True, required=False)

    # ---------- errors: one JSON format {"error": "..."} ----------
    @app.errorhandler(FleetError)
    def handle_fleet_error(exc):
        return jsonify({"error": exc.message}), exc.status

    @app.errorhandler(HTTPException)
    def handle_http_error(exc):
        if request.path.startswith("/api"):
            return jsonify({"error": exc.description}), exc.code
        return exc

    @app.errorhandler(sqlite3.Error)
    def handle_db_error(_exc):
        return jsonify({"error": "Database error. Please try again."}), 500

    @app.errorhandler(Exception)
    def handle_unexpected(exc):
        if isinstance(exc, HTTPException):
            return handle_http_error(exc)
        app.logger.exception("Unhandled error")
        return jsonify({"error": "Something went wrong on the server"}), 500

    # ---------- pages ----------
    @app.get("/login")
    def login_page():
        return render_template("login.html", title="Log in", page="login", user=None,
                               next_url=safe_next(request.args.get("next")))

    @app.get("/register")
    def register_page():
        return render_template("register.html", title="Create account", page="register", user=None,
                               next_url=safe_next(request.args.get("next")))

    @app.get("/")
    def dashboard_page():
        user = current_user()
        if user and user["role"] == "renter":
            return redirect(url_for("rent_page"))
        return page("dashboard.html", "Dashboard", "dashboard", STAFF)

    @app.get("/vehicles")
    def vehicles_page():
        user = current_user()
        title = "My vehicles" if user and user["role"] == "driver" else "Vehicles"
        return page("vehicles.html", title, "vehicles", STAFF)

    @app.get("/fuel")
    def fuel_page():
        return page("fuel.html", "Fuel log", "fuel", ("owner", "driver"))

    @app.get("/maintenance")
    def maintenance_page():
        return page("maintenance.html", "Maintenance", "maintenance", STAFF,
                    categories=maintenance_categories())

    @app.get("/rentals")
    def rentals_page():
        return page("rentals.html", "Rentals", "rentals", ("owner",))

    @app.get("/rent")
    def rent_page():
        return page("rent.html", "Rent a vehicle", "rent", ("renter",))

    @app.get("/payments")
    def payments_page():
        return page("payments.html", "Payments", "payments", ("owner",))

    @app.get("/pay/<int:rental_id>")
    def pay_page(rental_id):
        """Demo GCash checkout for one confirmed booking."""
        user = current_user()
        if user is None:
            return redirect(url_for("login_page", next=request.path))
        if user["role"] != "renter":
            return notice("Only renters pay for their own bookings here.", 403)
        try:
            rental = rentals.get_rental(db(), rental_id)
        except NotFoundError:
            return notice("That booking was not found.", 404)
        if rental["renter_id"] != user["id"]:
            return notice("That booking is not yours.", 403)
        if rental["payment_status"] == "paid":
            return redirect(url_for("receipt_page", payment_id=rental["payment_id"]))
        if rental["status"] not in payments.PAYABLE_RENTAL_STATUSES:
            return notice("You can pay once the owner confirms your booking.", 409)
        return render_template("pay.html", title="Pay with GCash", page="pay", user=user, rental=rental,
                               plan=payments.plan(db(), rental))

    @app.get("/receipt/<int:payment_id>")
    def receipt_page(payment_id):
        user = current_user()
        if user is None:
            return redirect(url_for("login_page", next=request.path))
        try:
            payment = payments.get_payment(db(), payment_id)
        except NotFoundError:
            return notice("That receipt was not found.", 404)
        allowed = user["role"] == "owner" or (user["role"] == "renter" and payment["renter_id"] == user["id"])
        if not allowed or payment["status"] not in ("paid", "refunded"):
            return notice("That receipt is not available to you.", 403)
        totals = payments.plan(db(), {"id": payment["rental_id"], "total_price": payment["total_price"]})
        return render_template("receipt.html", title="Receipt", page="receipt", user=user,
                               payment=payments.present(payment), totals=totals)

    def wallet_page(view, token, status=200):
        """The practice GCash screen on the phone, for a rental payment or a mechanic's bill."""
        return render_template("gcash.html", title="GCash demo", page="gcash", user=current_user(), token=token,
                               view=view), status

    @app.get("/gcash/<token>")
    def gcash_page(token):
        """What the QR code on the checkout opens: a practice GCash screen (no login, the code itself is the key)."""
        try:
            payment = payments.get_by_token(db(), token)
        except NotFoundError:
            return notice("This payment code was not found.", 404)
        if payment["channel"] != "qr":
            return notice("This payment code was not found.", 404)
        expired = payment["status"] == "pending" and payments.qr_expired(payment)
        if payment["status"] == "pending" and not expired:
            problem = None
        else:
            problem = "paid" if payment["status"] == "paid" else ("expired" if expired else "void")
        shown = payments.present(payment)
        view = {"kind": "rental", "problem": problem, "amount": payment["amount"], "reference": payment["reference"],
                "rows": [("Pay to", "Fleet Log (demo)"),
                         ("For", f"{payment['plate']}, {payment['start_date']} to {payment['end_date']}")],
                "expires_at": shown.get("expires_at"), "approve_url": f"/api/gcash-demo/{token}/approve",
                "wallet": payments.demo_wallet(token, payment["amount"])}
        return wallet_page(view, token, 200 if problem in (None, "paid") else 410)

    @app.get("/bill/<token>")
    def bill_page(token):
        """What a mechanic's bill QR opens. Never-seen code: 404. A used, replaced or expired code: 410 'no longer valid'."""
        try:
            code, bill = bills.code_by_token(db(), token)
        except NotFoundError:
            return notice("This payment code was not found.", 404)
        problem = bills.code_problem(code, bill)
        view = {"kind": "bill", "problem": problem, "amount": bill["amount"], "reference": bill["reference"],
                "rows": [("Pay to", f"{bill['mechanic_name'] or 'Mechanic'} (demo)"),
                         ("For", f"{bill['plate']}, {bill['description']}")],
                "expires_at": bills.expires_at_of(code["created_at"]), "approve_url": f"/api/bill-demo/{token}/approve",
                "wallet": payments.demo_wallet(token, bill["amount"])}
        return wallet_page(view, token, 200 if problem in (None, "paid") else 410)

    @app.get("/users")
    def users_page():
        return page("users.html", "Users", "users", ("owner",))

    @app.get("/reports")
    def reports_page():
        return page("reports.html", "Monthly report", "reports", ("owner",))

    @app.get("/pipeline")
    def pipeline_page():
        return page("pipeline.html", "Pipeline", "pipeline", ("owner",))

    @app.get("/compare")
    def compare_page():
        return page("compare.html", "AI slop vs engineered", "compare", ("owner",))

    @app.get("/architecture")
    def architecture_page():
        return send_from_directory(os.path.join(ROOT, "docs"), "architecture.html")

    @app.get("/labels")
    def labels_page():
        """Printable QR stickers: all vehicles, or one with ?vehicle_id=."""
        only = optional_id("vehicle_id")
        def build():
            rows = [repo.get_vehicle(db(), only)] if only else repo.list_vehicles(db())
            return [{**v, "url": qr.scan_url(public_base(), v["qr_token"]),
                     "svg": qr.qr_svg(qr.scan_url(public_base(), v["qr_token"]))} for v in rows]
        user = current_user()
        labels = build() if user and user["role"] == "owner" else []
        return page("labels.html", "QR labels", "labels", ("owner",), labels=labels)

    @app.get("/q/<token>")
    def vehicle_sheet(token):
        """What a scan opens. Anyone sees the plate and rental price; staff see more, by role."""
        vehicle = repo.find_vehicle_by_token(db(), token)
        if vehicle is None:
            return notice("This QR code is not recognised. It may have been replaced by a newer label.", 404)
        user = current_user()
        caps = access.vehicle_caps(user, vehicle)
        return render_template(
            "sheet.html", title=vehicle["plate"], page="sheet", user=user, vehicle=vehicle, caps=caps,
            kind_label=vehicle_from_row(vehicle).LABEL,
            booked=rentals.booked_ranges(db(), vehicle["id"], today()),
            income=rentals.income(db(), vehicle["id"]) if caps["income"] else None,
            categories=maintenance_categories())

    # ---------- API: auth ----------
    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok"})

    def public_user(user):
        return {k: user[k] for k in ("id", "username", "full_name", "role")}

    @app.post("/api/register")
    def register():
        """Public sign-up makes renter accounts only. Staff accounts are created by the owner (POST /api/users)."""
        data = payload()
        if str(data.get("role") or "renter").lower() != "renter":
            raise PermissionDenied("Sign-up is for renters. Ask the fleet owner to create a staff account for you")
        clean = validation.validate_user({**data, "role": "renter"})
        user_id = repo.create_user(db(), clean["username"], clean["full_name"], "renter",
                                   generate_password_hash(clean["password"]))
        session["user_id"] = user_id
        return jsonify(public_user(repo.find_user_by_id(db(), user_id))), 201

    @app.post("/api/login")
    def login():
        data = payload()
        username = str(data.get("username") or "").strip().lower()
        user = repo.find_user(db(), username)
        if user is None or not check_password_hash(user["password_hash"], str(data.get("password") or "")):
            raise AuthError("Invalid username or password")
        session["user_id"] = user["id"]
        return jsonify(public_user(user))

    @app.post("/api/logout")
    def logout():
        session.clear()
        return "", 204

    @app.get("/api/summary")
    @api_role()
    def my_summary():
        """What needs this person's attention right now (dashboard to-do list and menu counts)."""
        return jsonify(summary.build(db(), current_user(), today()))

    @app.get("/api/me")
    @api_role()
    def me():
        return jsonify(public_user(current_user()))

    # ---------- API: users (owner only) ----------
    @app.get("/api/users")
    @api_role("owner")
    def users_list():
        role = request.args.get("role")
        if role not in (None, *validation.ROLES):
            raise ValidationError("Role must be owner, driver, mechanic or renter")
        limit, offset = page_args()
        return listing(repo.list_users(db(), role, limit, offset), repo.count_users_with_role(db(), role))

    @app.post("/api/users")
    @api_role("owner")
    def users_create():
        clean = validation.validate_user(payload())
        user_id = repo.create_user(db(), clean["username"], clean["full_name"], clean["role"],
                                   generate_password_hash(clean["password"]))
        return jsonify(public_user(repo.find_user_by_id(db(), user_id))), 201

    @app.delete("/api/users/<int:user_id>")
    @api_role("owner")
    def users_delete(user_id):
        if user_id == current_user()["id"]:
            raise ValidationError("You cannot delete the account you are using")
        repo.delete_user(db(), user_id)
        return "", 204

    # ---------- API: vehicles ----------
    @app.get("/api/vehicles")
    @api_role(*STAFF)
    def vehicles_list():
        user = current_user()
        scope = access.vehicle_scope(db(), user)
        items = [v for v in reports.fleet_overview(db())
                 if (scope is None or v["id"] in scope) and matches(v, request.args.get("q") or "")]
        limit, offset = page_args(optional=True)
        total = len(items)
        if limit is not None:
            items = items[offset:offset + limit]
        return listing([access.present_vehicle(v, user["role"]) for v in items], total)

    @app.post("/api/vehicles/rates")
    @api_role("owner")
    def vehicles_set_rates():
        """Give a starting rental rate to every vehicle of a type that has no rate yet."""
        updated = repo.set_missing_rates(db(), validation.validate_rates(payload()))
        return jsonify({"updated": updated})

    @app.get("/api/vehicles/<int:vehicle_id>")
    @api_role(*STAFF)
    def vehicles_get(vehicle_id):
        user = current_user()
        access.require_vehicle(db(), user, vehicle_id)
        return jsonify(repo.get_vehicle(db(), vehicle_id))

    @app.post("/api/vehicles")
    @api_role("owner")
    def vehicles_create():
        clean = validation.validate_vehicle(payload())
        return jsonify(repo.insert_vehicle(db(), clean, owner_id=current_user()["id"])), 201

    @app.put("/api/vehicles/<int:vehicle_id>")
    @api_role("owner")
    def vehicles_update(vehicle_id):
        clean = validation.validate_vehicle(payload())
        return jsonify(repo.update_vehicle(db(), vehicle_id, clean))

    @app.delete("/api/vehicles/<int:vehicle_id>")
    @api_role("owner")
    def vehicles_delete(vehicle_id):
        repo.delete_vehicle(db(), vehicle_id)
        return "", 204

    @app.get("/api/vehicles/<int:vehicle_id>/efficiency")
    @api_role("owner", "driver")
    def vehicles_efficiency(vehicle_id):
        access.require_vehicle(db(), current_user(), vehicle_id)
        return jsonify(reports.vehicle_efficiency(db(), vehicle_id))

    @app.get("/api/vehicles/<int:vehicle_id>/expenses")
    @api_role(*STAFF)
    def vehicles_expenses(vehicle_id):
        """Fuel and maintenance spending of one vehicle, only the categories this role may see."""
        user = current_user()
        vehicle = repo.get_vehicle(db(), vehicle_id)
        if not access.vehicle_caps(user, vehicle)["expenses"]:
            raise PermissionDenied("You cannot see the expenses of this vehicle")
        limit, offset = page_args(default=10)
        start = end = None
        if request.args.get("month"):
            start, end = reports.month_range(validation.parse_month(request.args["month"]))
        return jsonify(expenses.vehicle_ledger(
            db(), vehicle_id, allowed=access.expense_categories(user["role"]),
            category=request.args.get("category") or None, start=start, end=end, limit=limit, offset=offset))

    def csv_response(text, name):
        response = Response(text, mimetype="text/csv")
        response.headers["Content-Disposition"] = f'attachment; filename="{name}"'
        return response

    @app.get("/api/vehicles/<int:vehicle_id>/expenses.csv")
    @api_role(*STAFF)
    def vehicles_expenses_csv(vehicle_id):
        """Same rows and same role limits as the expense list, but all of them in one file."""
        user = current_user()
        vehicle = repo.get_vehicle(db(), vehicle_id)
        if not access.vehicle_caps(user, vehicle)["expenses"]:
            raise PermissionDenied("You cannot see the expenses of this vehicle")
        data = expenses.vehicle_ledger(db(), vehicle_id, allowed=access.expense_categories(user["role"]), limit=100000)
        rows = [[i["date"], i["category"], i["description"], i["odometer_km"], i["amount"]] for i in data["items"]]
        text = exporting.to_csv(["Date", "Category", "Details", "Odometer (km)", "Amount (PHP)"], rows)
        return csv_response(text, f'{vehicle["plate"].replace(" ", "-")}-expenses.csv')

    @app.get("/api/vehicles/<int:vehicle_id>/qr.<fmt>")
    @api_role("owner")
    def vehicles_qr(vehicle_id, fmt):
        vehicle = repo.get_vehicle(db(), vehicle_id)
        link = qr.scan_url(public_base(), vehicle["qr_token"])
        if fmt == "svg":
            return Response(qr.qr_svg(link), mimetype="image/svg+xml")
        if fmt == "png":
            response = Response(qr.qr_png(link), mimetype="image/png")
            response.headers["Content-Disposition"] = f'attachment; filename="{vehicle["plate"].replace(" ", "-")}-qr.png"'
            return response
        raise ValidationError("Format must be svg or png")

    # ---------- API: fuel logs ----------
    @app.get("/api/fuel-logs")
    @api_role("owner", "driver")
    def fuel_list():
        user = current_user()
        vehicle_id = optional_id("vehicle_id")
        if vehicle_id is not None:
            access.require_vehicle(db(), user, vehicle_id)
        scope = access.vehicle_scope(db(), user)
        limit, offset = limit_offset()
        return listing(repo.list_fuel_logs(db(), vehicle_id, limit, offset, vehicle_ids=scope),
                       repo.count_fuel_logs(db(), vehicle_id, vehicle_ids=scope))

    @app.get("/api/fuel-logs/<int:log_id>")
    @api_role("owner", "driver")
    def fuel_get(log_id):
        log = repo.get_fuel_log(db(), log_id)
        access.require_vehicle(db(), current_user(), log["vehicle_id"])
        return jsonify(log)

    @app.post("/api/fuel-logs")
    @api_role("owner", "driver")
    def fuel_create():
        data = payload()
        vehicle_id = validation.get_number(data, "vehicle_id", "Vehicle", 1, 10**9, integer=True)
        access.require_vehicle(db(), current_user(), vehicle_id)
        clean = validation.validate_fuel(data, today())
        return jsonify(repo.insert_fuel_log(db(), vehicle_id, clean, driver_id=current_user()["id"])), 201

    @app.put("/api/fuel-logs/<int:log_id>")
    @api_role("owner", "driver")
    def fuel_update(log_id):
        access.require_vehicle(db(), current_user(), repo.get_fuel_log(db(), log_id)["vehicle_id"])
        clean = validation.validate_fuel(payload(), today())
        return jsonify(repo.update_fuel_log(db(), log_id, clean))

    @app.delete("/api/fuel-logs/<int:log_id>")
    @api_role("owner")
    def fuel_delete(log_id):
        repo.delete_fuel_log(db(), log_id)
        return "", 204

    # ---------- API: maintenance ----------
    @app.get("/api/maintenance/tasks")
    @api_role("owner", "mechanic")
    def tasks_list():
        vehicle_id = optional_id("vehicle_id")
        limit, offset = page_args(optional=True)
        return listing(repo.list_tasks(db(), vehicle_id, limit, offset), repo.count_tasks(db(), vehicle_id))

    @app.get("/api/maintenance/requests")
    @api_role(*STAFF)
    def requests_list():
        """Problems drivers reported. A driver sees only the ones on their own vehicles."""
        status = request.args.get("status")
        if status not in (None, *issues.STATUSES):
            raise ValidationError("Status must be one of: " + ", ".join(issues.STATUSES))
        scope = access.vehicle_scope(db(), current_user())
        vehicle_id = optional_id("vehicle_id")
        limit, offset = page_args(default=10)
        return listing(issues.list_requests(db(), scope, status, vehicle_id, limit, offset),
                       issues.count_requests(db(), scope, status, vehicle_id))

    @app.post("/api/maintenance/requests")
    @api_role("owner", "driver")
    def requests_create():
        clean = validation.validate_request(payload())
        access.require_vehicle(db(), current_user(), clean["vehicle_id"])
        return jsonify(issues.create_request(db(), clean, current_user())), 201

    @app.patch("/api/maintenance/requests/<int:request_id>")
    @api_role(*STAFF)
    def requests_update(request_id):
        data = payload()
        status = str(data.get("status") or "").strip().lower()
        return jsonify(issues.change_status(db(), request_id, status, data.get("response"), current_user()))

    @app.post("/api/maintenance/tasks")
    @api_role("owner", "mechanic")
    def tasks_create():
        return jsonify(repo.insert_task(db(), validation.validate_task(payload(), today()))), 201

    @app.get("/api/maintenance/alerts")
    @api_role(*STAFF)
    def alerts_list():
        state = request.args.get("state")
        if state not in (None, "attention", "overdue", "due_soon", "ok"):
            raise ValidationError("state must be attention, overdue, due_soon or ok")
        scope = access.vehicle_scope(db(), current_user())
        alerts = [a for a in reports.maintenance_alerts(db(), today(), state)
                  if scope is None or a["vehicle_id"] in scope]
        limit, offset = page_args(optional=True)
        total = len(alerts)
        return listing(alerts if limit is None else alerts[offset:offset + limit], total)

    @app.get("/api/maintenance/records")
    @api_role("owner", "mechanic")
    def records_list():
        limit, offset = limit_offset()
        vehicle_id = optional_id("vehicle_id")
        return listing(repo.list_records(db(), vehicle_id, limit, offset), repo.count_records(db(), vehicle_id))

    @app.post("/api/maintenance/records")
    @api_role("owner", "mechanic")
    def records_create():
        clean = validation.validate_record(payload(), today())
        return jsonify(repo.insert_record(db(), clean, mechanic_id=current_user()["id"])), 201

    @app.delete("/api/maintenance/records/<int:record_id>")
    @api_role("owner")
    def records_delete(record_id):
        repo.delete_record(db(), record_id)
        return "", 204

    # ---------- API: mechanic bills (the owner pays them by QR) ----------
    @app.post("/api/bills")
    @api_role("mechanic")
    def bill_create():
        clean = validation.validate_record(payload(), today())
        bill, token = bills.create_bill(db(), clean, current_user())
        return jsonify({**bill, "qr_url": f"{public_base()}/bill/{token}"}), 201

    @app.get("/api/bills")
    @api_role("owner", "mechanic")
    def bills_list():
        status = request.args.get("status")
        if status not in (None, *bills.STATUSES):
            raise ValidationError("Status must be one of: " + ", ".join(bills.STATUSES))
        limit, offset = page_args(default=10)
        return listing(bills.list_bills(db(), current_user(), status, limit, offset),
                       bills.count_bills(db(), current_user(), status))

    def own_bill(bill_id):
        bill = bills.get_bill(db(), bill_id)
        if not bills.can_see(current_user(), bill):
            raise PermissionDenied("This bill is not yours")
        return bill

    @app.get("/api/bills/<int:bill_id>")
    @api_role("owner", "mechanic")
    def bill_get(bill_id):
        return jsonify(bills.present(db(), own_bill(bill_id)))

    @app.post("/api/bills/<int:bill_id>/qr")
    @api_role("owner", "mechanic")
    def bill_new_qr(bill_id):
        """A fresh QR code (the old one stops working). Needed after a decline or when the code ran out of time."""
        token, expires = bills.issue_code(db(), own_bill(bill_id), current_user())
        return jsonify({"qr_url": f"{public_base()}/bill/{token}", "expires_at": expires}), 201

    @app.get("/api/bills/<int:bill_id>/qr.svg")
    @api_role("owner", "mechanic")
    def bill_qr(bill_id):
        token = bills.qr_token_for(db(), own_bill(bill_id), current_user())
        return Response(qr.qr_svg(f"{public_base()}/bill/{token}"), mimetype="image/svg+xml")

    @app.post("/api/bills/<int:bill_id>/cancel")
    @api_role("owner", "mechanic")
    def bill_cancel(bill_id):
        return jsonify(bills.cancel_bill(db(), bill_id, current_user()))

    @app.post("/api/bill-demo/<token>/approve")
    def bill_demo_approve(token):
        """The practice GCash page calls this. No login: like a real wallet app, the QR code is the only key."""
        return jsonify(bills.approve(db(), token, payload().get("pin")))

    # ---------- API: rentals ----------
    @app.get("/api/rentable-vehicles")
    @api_role("owner", "renter")
    def rentable_vehicles():
        """Vehicles with a rental rate. Only what a renter needs: no odometer, costs or driver."""
        rows = [v for v in repo.list_vehicles(db()) if v["daily_rate"] > 0 and matches(v, request.args.get("q") or "")]
        limit, offset = page_args(default=10)
        shown = [{"id": v["id"], "plate": v["plate"], "kind_label": vehicle_from_row(v).LABEL,
                  "make_model": v["make_model"], "year": v["year"], "daily_rate": v["daily_rate"]}
                 for v in rows[offset:offset + limit]]
        return listing(shown, len(rows))

    @app.get("/api/rentals/quote")
    @api_role("owner", "renter")
    def rental_quote():
        clean = validation.validate_rental(request.args, today())
        vehicle = repo.get_vehicle(db(), clean["vehicle_id"])
        return jsonify(rentals.availability(db(), vehicle, date.fromisoformat(clean["start_date"]),
                                            date.fromisoformat(clean["end_date"])))

    @app.get("/api/rentals")
    @api_role("owner", "renter")
    def rentals_list():
        user = current_user()
        status = request.args.get("status")
        if status not in (None, *rentals.STATUSES):
            raise ValidationError("Status must be one of: " + ", ".join(rentals.STATUSES))
        renter_id = user["id"] if user["role"] == "renter" else None
        limit, offset = page_args(default=10)
        return listing(rentals.list_rentals(db(), renter_id, status, limit, offset),
                       rentals.count_rentals(db(), renter_id, status))

    @app.post("/api/rentals")
    @api_role("owner", "renter")
    def rentals_create():
        user = current_user()
        clean = validation.validate_rental(payload(), today(), staff=user["role"] == "owner")
        vehicle = repo.get_vehicle(db(), clean["vehicle_id"])
        renter = user if user["role"] == "renter" else None
        return jsonify(rentals.create_rental(db(), vehicle, clean, renter)), 201

    @app.patch("/api/rentals/<int:rental_id>")
    @api_role("owner", "renter")
    def rentals_update(rental_id):
        new_status = str(payload().get("status") or "").strip().lower()
        return jsonify(rentals.change_status(db(), rental_id, new_status, current_user(), today()))

    @app.post("/api/rentals/<int:rental_id>/payments")
    @api_role("owner", "renter")
    def payment_start(rental_id):
        """Renter: start a GCash (demo) payment by QR or by number. Owner: record cash. `amount` may be a part payment."""
        user, data = current_user(), payload()
        rental = rentals.get_rental(db(), rental_id)
        method = str(data.get("method") or "gcash").lower()
        amount = data.get("amount")
        if method == "cash":
            return jsonify(payments.record_cash(db(), rental, user, amount)), 201
        if method != "gcash":
            raise ValidationError("Method must be gcash or cash")
        channel = str(data.get("channel") or "number").lower()
        if channel == "qr":
            starter = payments.start_collect if user["role"] == "owner" else payments.start_qr  # owner: QR at the counter
            payment, token = starter(db(), rental, user, amount)
            return jsonify({**payment, "qr_url": f"{public_base()}/gcash/{token}"}), 201
        if channel != "number":
            raise ValidationError("Channel must be qr or number")
        mobile = validation.normalize_mobile(data.get("mobile"))
        return jsonify(payments.start_number(db(), rental, user, mobile, amount)), 201

    @app.get("/api/payments/<int:payment_id>")
    @api_role("owner", "renter")
    def payment_get(payment_id):
        payment = payments.get_payment(db(), payment_id)
        if not payments.can_see(current_user(), payment):
            raise PermissionDenied("This payment is not yours")
        return jsonify(payments.present(payment))

    @app.get("/api/payments/<int:payment_id>/qr.svg")
    @api_role("owner", "renter")
    def payment_qr(payment_id):
        user = current_user()
        payment = payments.get_payment(db(), payment_id)
        mine = payment["user_id"] == user["id"]  # the renter who started it, or the owner who is collecting
        if not mine or payment["channel"] != "qr":
            raise PermissionDenied("This payment is not yours")
        if payment["status"] != "pending":
            raise ValidationError("This payment is not waiting for a scan any more")
        return Response(qr.qr_svg(f"{public_base()}/gcash/{payment['qr_token']}"), mimetype="image/svg+xml")

    @app.post("/api/gcash-demo/<token>/approve")
    def gcash_demo_approve(token):
        """The practice GCash page calls this. No login: like a real wallet app, the QR code is the only key."""
        return jsonify(payments.approve_qr(db(), token, payload().get("pin")))

    @app.post("/api/payments/<int:payment_id>/confirm")
    @api_role("renter")
    def payment_confirm(payment_id):
        return jsonify(payments.confirm_gcash(db(), payment_id, current_user(), payload().get("otp")))

    @app.get("/api/payments")
    @api_role("owner", "renter")
    def payments_list():
        user = current_user()
        status = request.args.get("status")
        if status not in (None, "paid", "failed", "refunded"):
            raise ValidationError("Status must be paid, failed or refunded")
        renter_id = user["id"] if user["role"] == "renter" else None
        limit, offset = page_args(default=10)
        return listing(payments.list_payments(db(), renter_id, status, limit, offset),
                       payments.count_payments(db(), renter_id, status))

    @app.get("/api/payments.csv")
    @api_role("owner")
    def payments_csv():
        rows = [[p["paid_at"] or p["created_at"], p["reference"] or "", p["customer_name"], p["plate"], p["method"],
                 p["amount"], p["status"]] for p in payments.list_payments(db(), None, None, 100000, 0)]
        text = exporting.to_csv(["Date", "Reference", "Customer", "Vehicle", "Method", "Amount (PHP)", "Status"], rows)
        return csv_response(text, "payments.csv")

    @app.get("/api/payments/summary")
    @api_role("owner")
    def payments_summary():
        return jsonify(payments.summary(db()))

    # ---------- API: reports ----------
    def month_arg():
        return validation.parse_month(request.args.get("month") or today().strftime("%Y-%m"))

    @app.get("/api/reports/monthly")
    @api_role("owner")
    def report_monthly():
        return jsonify(reports.monthly_report(db(), month_arg()))

    @app.get("/api/reports/monthly.png")
    @api_role("owner")
    def report_chart():
        png = reports.render_chart(reports.monthly_report(db(), month_arg()))
        return Response(png, mimetype="image/png")

    # ---------- API: pipeline and external route API ----------
    @app.get("/api/pipeline/last")
    @api_role("owner")
    def pipeline_last():
        info = pipeline_run.last_run(db())
        return jsonify(info if info else {"run_id": None, "status": "never run", "stages": []})

    @app.post("/api/pipeline/run")
    @api_role("owner")
    def pipeline_start():
        summary = pipeline_run.run_pipeline(db(), app.config["IMPORT_CSV"], today())
        return jsonify(pipeline_run.last_run(db()) or summary), 201

    @app.get("/api/route-distance")
    @api_role("owner", "driver")
    def route_distance():
        try:
            lat1, lon1, lat2, lon2 = (float(request.args[k]) for k in ("lat1", "lon1", "lat2", "lon2"))
        except (KeyError, ValueError):
            raise ValidationError("Give lat1, lon1, lat2 and lon2 as numbers") from None
        return jsonify({"distance_km": osrm.route_distance_km(lat1, lon1, lat2, lon2)})

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG") == "1")
