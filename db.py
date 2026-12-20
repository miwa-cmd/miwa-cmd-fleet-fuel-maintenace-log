"""SQLite connection helpers, schema and small in-place migrations. All queries use ? placeholders."""
import secrets
import sqlite3

ROLE_LIST = ("owner", "driver", "mechanic", "renter")

USERS_COLUMNS = f"""(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ({", ".join(repr(r) for r in ROLE_LIST)})),
    password_hash TEXT NOT NULL
)"""

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS users {USERS_COLUMNS};
CREATE TABLE IF NOT EXISTS vehicles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plate TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('jeepney', 'van')),
    make_model TEXT NOT NULL,
    year INTEGER NOT NULL,
    odometer_km INTEGER NOT NULL DEFAULT 0,
    daily_rate REAL NOT NULL DEFAULT 0,
    qr_token TEXT,
    owner_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    driver_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS fuel_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    log_date TEXT NOT NULL,
    odometer_km INTEGER NOT NULL,
    liters REAL NOT NULL,
    price_per_liter REAL NOT NULL,
    total_cost REAL NOT NULL,
    full_tank INTEGER NOT NULL DEFAULT 1,
    driver_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    UNIQUE (vehicle_id, odometer_km)
);
CREATE INDEX IF NOT EXISTS idx_fuel_vehicle_date ON fuel_logs (vehicle_id, log_date);
CREATE TABLE IF NOT EXISTS maintenance_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    interval_km INTEGER,
    interval_days INTEGER,
    last_done_km INTEGER,
    last_done_date TEXT
);
CREATE TABLE IF NOT EXISTS maintenance_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    task_id INTEGER REFERENCES maintenance_tasks(id) ON DELETE SET NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    service_date TEXT NOT NULL,
    odometer_km INTEGER NOT NULL,
    cost REAL NOT NULL,
    mechanic_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS maintenance_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    reporter_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    description TEXT NOT NULL,
    urgency TEXT NOT NULL DEFAULT 'normal' CHECK (urgency IN ('low', 'normal', 'urgent')),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'in_progress', 'done', 'declined', 'cancelled')),
    response TEXT,
    handler_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_requests_vehicle_status ON maintenance_requests (vehicle_id, status);
CREATE TABLE IF NOT EXISTS rentals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    renter_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    customer_name TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    days INTEGER NOT NULL,
    daily_rate REAL NOT NULL,
    total_price REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'confirmed', 'completed', 'cancelled', 'rejected')),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rentals_vehicle_dates ON rentals (vehicle_id, start_date, end_date);
CREATE INDEX IF NOT EXISTS idx_rentals_renter ON rentals (renter_id);
CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rental_id INTEGER NOT NULL REFERENCES rentals(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    method TEXT NOT NULL CHECK (method IN ('gcash', 'cash')),
    amount REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'paid', 'failed', 'refunded')),
    reference TEXT,
    mobile_last4 TEXT,
    otp_hash TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    channel TEXT NOT NULL DEFAULT 'number',
    qr_token TEXT,
    created_at TEXT NOT NULL,
    paid_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_payments_rental ON payments (rental_id);
CREATE TABLE IF NOT EXISTS bills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    mechanic_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    task_id INTEGER REFERENCES maintenance_tasks(id) ON DELETE SET NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    service_date TEXT NOT NULL,
    odometer_km INTEGER NOT NULL,
    amount REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'paid', 'cancelled')),
    reference TEXT,
    record_id INTEGER REFERENCES maintenance_records(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    paid_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_bills_vehicle ON bills (vehicle_id, status);
CREATE TABLE IF NOT EXISTS bill_codes (
    token TEXT PRIMARY KEY,
    bill_id INTEGER NOT NULL REFERENCES bills(id) ON DELETE CASCADE,
    state TEXT NOT NULL DEFAULT 'active' CHECK (state IN ('active', 'used', 'void')),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bill_codes_bill ON bill_codes (bill_id);
CREATE TABLE IF NOT EXISTS pipeline_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    run_at TEXT NOT NULL,
    stage TEXT NOT NULL,
    status TEXT NOT NULL,
    records_in INTEGER NOT NULL,
    records_out INTEGER NOT NULL,
    rejected INTEGER NOT NULL,
    seconds REAL NOT NULL,
    details TEXT NOT NULL DEFAULT '[]'
);
"""


def new_qr_token():
    """Random, unguessable id printed inside a vehicle's QR code (16 URL-safe characters)."""
    return secrets.token_urlsafe(12)


def connect(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _columns(conn, table):
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}  # table is a constant


def _rebuild_users_table(conn):
    """SQLite cannot change a CHECK rule in place, so copy users into a new table (official 12-step method)."""
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.executescript(
            f"""
            BEGIN;
            CREATE TABLE users_new {USERS_COLUMNS};
            INSERT INTO users_new (id, username, full_name, role, password_hash)
                SELECT id, username, full_name, role, password_hash FROM users;
            DROP TABLE users;
            ALTER TABLE users_new RENAME TO users;
            COMMIT;
            """
        )
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def migrate(conn):
    """Bring a database made by an older version up to date. Safe to run on every start."""
    existing = _columns(conn, "vehicles")
    if "daily_rate" not in existing:
        conn.execute("ALTER TABLE vehicles ADD COLUMN daily_rate REAL NOT NULL DEFAULT 0")
    if "qr_token" not in existing:
        conn.execute("ALTER TABLE vehicles ADD COLUMN qr_token TEXT")
    for row in conn.execute("SELECT id FROM vehicles WHERE qr_token IS NULL").fetchall():
        conn.execute("UPDATE vehicles SET qr_token = ? WHERE id = ?", (new_qr_token(), row["id"]))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_vehicles_qr_token ON vehicles (qr_token)")
    conn.commit()

    pay_cols = _columns(conn, "payments")
    if "channel" not in pay_cols:
        conn.execute("ALTER TABLE payments ADD COLUMN channel TEXT NOT NULL DEFAULT 'number'")
        conn.execute("UPDATE payments SET channel = 'cash' WHERE method = 'cash'")
    if "qr_token" not in pay_cols:
        conn.execute("ALTER TABLE payments ADD COLUMN qr_token TEXT")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_qr_token ON payments (qr_token)")
    conn.commit()

    users_sql = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'users'").fetchone()["sql"]
    if "'renter'" not in users_sql:
        _rebuild_users_table(conn)


def init_db(path):
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        migrate(conn)
        conn.commit()
    finally:
        conn.close()
