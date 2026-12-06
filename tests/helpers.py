"""Shared test helpers: a throw-away database with a small seed."""
import os
import tempfile
from datetime import date

from werkzeug.security import generate_password_hash

import scripts.seed as seed_module
from app import create_app
from db import connect

TODAY = date(2026, 12, 6)


def fast_hash(password):
    return generate_password_hash(password, method="pbkdf2:sha256:1000")


def make_app():
    """Return (app, tmpdir). Passwords use a cheap hash so tests stay fast."""
    tmp = tempfile.TemporaryDirectory()
    seed_module.generate_password_hash = fast_hash
    csv_path = os.path.join(tmp.name, "fuel_import.csv")
    app = create_app({
        "DATABASE": os.path.join(tmp.name, "test.db"), "AUTO_SEED": False, "TESTING": True,
        "TODAY": TODAY.isoformat(), "IMPORT_CSV": csv_path, "SECRET_KEY": "test",
    })
    conn = connect(app.config["DATABASE"])
    try:
        seed_module.seed(conn, users_per_role=3, vehicle_count=4, today=TODAY, csv_path=csv_path)
    finally:
        conn.close()
    return app, tmp


def login(client, username, password="demo12345"):
    return client.post("/api/login", json={"username": username, "password": password})
