"""Flask app: pages, REST API under /api, error handling. Run: flask --app app run --debug"""
import os
import sqlite3
from datetime import date
from functools import wraps

from dotenv import load_dotenv
from flask import (Flask, Response, g, jsonify, redirect, render_template, request,
                   send_from_directory, session, url_for)
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from db import connect, init_db
from exceptions import (AuthError, FleetError, PermissionDenied, ValidationError)
from pipeline import run as pipeline_run
from services import access, osrm, repo, reports, validation

load_dotenv()
ROOT = os.path.dirname(os.path.abspath(__file__))


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        DATABASE=os.getenv("DATABASE_PATH", "fleet.db"),
        SECRET_KEY=os.getenv("SECRET_KEY", "dev-only-change-me"),
        SESSION_COOKIE_SAMESITE="Lax",
        AUTO_SEED=True,
        TODAY=None,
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
        return configured or date.today()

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

    def page(template, title, name):
        user = current_user()
        if user is None:
            return redirect(url_for("login_page"))
        if not access.can_open(user["role"], name):
            return redirect(url_for("dashboard_page"))  # your role has no page here
        return render_template(template, title=title, page=name, user=user)

    @app.context_processor
    def inject_access():
        user = current_user()
        return {"can_see": lambda slug: bool(user) and access.can_open(user["role"], slug)}

    def scope():
        """Driver's user id (they only see their own vehicles) or None for everyone else."""
        return access.driver_scope(current_user())

    def ensure_vehicle(vehicle_id):
        driver = scope()
        if driver is not None and repo.get_vehicle(db(), vehicle_id)["driver_id"] != driver:
            raise PermissionDenied("That vehicle is not assigned to you")

    def allowed_ids():
        return {v["id"] for v in repo.list_vehicles(db(), scope())}

    def limit_offset():
        limit = validation.get_number(request.args, "limit", "limit", 1, 500, integer=True, required=False) or 100
        offset = validation.get_number(request.args, "offset", "offset", 0, 10**7, integer=True, required=False) or 0
        return limit, offset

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
        return render_template("login.html", title="Log in", page="login", user=None)

    @app.get("/register")
    def register_page():
        return render_template("register.html", title="Create account", page="register", user=None)

    @app.get("/")
    def dashboard_page():
        return page("dashboard.html", "Dashboard", "dashboard")

    @app.get("/vehicles")
    def vehicles_page():
        return page("vehicles.html", "Vehicles", "vehicles")

    @app.get("/fuel")
    def fuel_page():
        return page("fuel.html", "Fuel log", "fuel")

    @app.get("/maintenance")
    def maintenance_page():
        return page("maintenance.html", "Maintenance", "maintenance")

    @app.get("/reports")
    def reports_page():
        return page("reports.html", "Monthly report", "reports")

    @app.get("/pipeline")
    def pipeline_page():
        return page("pipeline.html", "Pipeline", "pipeline")

    @app.get("/team")
    def team_page():
        return page("team.html", "Team accounts", "team")

    @app.get("/compare")
    def compare_page():
        return page("compare.html", "AI slop vs engineered", "compare")

    @app.get("/architecture")
    def architecture_page():
        return send_from_directory(os.path.join(ROOT, "docs"), "architecture.html")

    # ---------- API: auth ----------
    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok"})

    def public_user(user):
        return {k: user[k] for k in ("id", "username", "full_name", "role")}

    @app.post("/api/register")
    def register():
        clean = validation.validate_user(payload())
        if clean["role"] != "owner":  # anyone can sign up as a fleet owner; staff accounts come from an owner
            raise PermissionDenied("Driver and mechanic accounts are created by a fleet owner")
        user_id = repo.create_user(db(), clean["username"], clean["full_name"], clean["role"],
                                   generate_password_hash(clean["password"]))
        session["user_id"] = user_id
        return jsonify(public_user(repo.find_user_by_id(db(), user_id))), 201

    @app.get("/api/users")
    @api_role("owner")
    def users_list():
        return jsonify(repo.list_users(db()))

    @app.post("/api/users")
    @api_role("owner")
    def users_create():
        clean = validation.validate_user(payload())
        user_id = repo.create_user(db(), clean["username"], clean["full_name"], clean["role"],
                                   generate_password_hash(clean["password"]))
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

    @app.get("/api/me")
    @api_role()
    def me():
        return jsonify(public_user(current_user()))

    # ---------- API: vehicles ----------
    @app.get("/api/vehicles")
    @api_role()
    def vehicles_list():
        ids = allowed_ids()
        return jsonify([row for row in reports.fleet_overview(db()) if row["id"] in ids])

    @app.get("/api/vehicles/<int:vehicle_id>")
    @api_role()
    def vehicles_get(vehicle_id):
        ensure_vehicle(vehicle_id)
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
    @api_role()
    def vehicles_efficiency(vehicle_id):
        ensure_vehicle(vehicle_id)
        return jsonify(reports.vehicle_efficiency(db(), vehicle_id))

    # ---------- API: fuel logs ----------
    @app.get("/api/fuel-logs")
    @api_role("owner", "driver")
    def fuel_list():
        limit, offset = limit_offset()
        vehicle_id = optional_id("vehicle_id")
        if vehicle_id is not None:
            ensure_vehicle(vehicle_id)
        return jsonify(repo.list_fuel_logs(db(), vehicle_id, limit, offset, driver_id=scope()))

    @app.get("/api/fuel-logs/<int:log_id>")
    @api_role("owner", "driver")
    def fuel_get(log_id):
        log = repo.get_fuel_log(db(), log_id)
        ensure_vehicle(log["vehicle_id"])
        return jsonify(log)

    @app.post("/api/fuel-logs")
    @api_role("owner", "driver")
    def fuel_create():
        data = payload()
        vehicle_id = validation.get_number(data, "vehicle_id", "Vehicle", 1, 10**9, integer=True)
        ensure_vehicle(vehicle_id)
        clean = validation.validate_fuel(data, today())
        return jsonify(repo.insert_fuel_log(db(), vehicle_id, clean, driver_id=current_user()["id"])), 201

    @app.put("/api/fuel-logs/<int:log_id>")
    @api_role("owner", "driver")
    def fuel_update(log_id):
        ensure_vehicle(repo.get_fuel_log(db(), log_id)["vehicle_id"])
        clean = validation.validate_fuel(payload(), today())
        return jsonify(repo.update_fuel_log(db(), log_id, clean))

    @app.delete("/api/fuel-logs/<int:log_id>")
    @api_role("owner")
    def fuel_delete(log_id):
        repo.delete_fuel_log(db(), log_id)
        return "", 204

    # ---------- API: maintenance ----------
    @app.get("/api/maintenance/tasks")
    @api_role()
    def tasks_list():
        vehicle_id = optional_id("vehicle_id")
        if vehicle_id is not None:
            ensure_vehicle(vehicle_id)
        return jsonify(repo.list_tasks(db(), vehicle_id, driver_id=scope()))

    @app.post("/api/maintenance/tasks")
    @api_role("owner", "mechanic")
    def tasks_create():
        return jsonify(repo.insert_task(db(), validation.validate_task(payload(), today()))), 201

    @app.get("/api/maintenance/alerts")
    @api_role()
    def alerts_list():
        state = request.args.get("state")
        if state not in (None, "attention", "overdue", "due_soon", "ok"):
            raise ValidationError("state must be attention, overdue, due_soon or ok")
        ids = allowed_ids()
        return jsonify([row for row in reports.maintenance_alerts(db(), today(), state) if row["vehicle_id"] in ids])

    @app.get("/api/maintenance/records")
    @api_role()
    def records_list():
        limit, offset = limit_offset()
        vehicle_id = optional_id("vehicle_id")
        if vehicle_id is not None:
            ensure_vehicle(vehicle_id)
        return jsonify(repo.list_records(db(), vehicle_id, limit, offset, driver_id=scope()))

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
