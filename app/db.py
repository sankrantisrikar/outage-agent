"""SQLite schema and synthetic seed data. Corvanet is an invented provider. No real people."""
import sqlite3

from .nlu import DAY_ORDER

AREAS = ("Northgate", "Riverside", "Hillcrest", "Lakeview", "Eastfield", "Oldtown")
PERIODS = ("morning", "afternoon", "evening")
SLOT_KEYS = tuple(f"{d}-{p}" for d in DAY_ORDER for p in PERIODS)

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (account_id TEXT PRIMARY KEY, name TEXT, area TEXT, pin TEXT, plan TEXT);
CREATE TABLE IF NOT EXISTS outages (area TEXT PRIMARY KEY, cause TEXT, eta_hours INTEGER);
CREATE TABLE IF NOT EXISTS bills (account_id TEXT PRIMARY KEY, amount REAL, prev_amount REAL, due_day INTEGER, reason TEXT);
CREATE TABLE IF NOT EXISTS bookings (
  id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT NOT NULL UNIQUE, area TEXT NOT NULL, slot TEXT NOT NULL,
  UNIQUE (area, slot));
"""
REASONS = ("none", "plan_change", "late_fee", "promo_ended")


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(path: str, reset: bool = True) -> None:
    """Create tables and load synthetic rows: 12 accounts (10001..10012), 2 active outages."""
    conn = connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    if reset:
        for table in ("accounts", "outages", "bills", "bookings"):
            conn.execute(f"DROP TABLE IF EXISTS {table}")
    conn.executescript(SCHEMA)
    for i in range(12):
        acct, area = str(10001 + i), AREAS[i % len(AREAS)]
        pin = f"{(i * 1234 + 4321) % 10000:04d}"
        prev = 40.0 + 5 * (i % 4)
        bump = (0.0, 10.0, 7.5, 15.0)[i % 4]
        conn.execute("INSERT OR IGNORE INTO accounts VALUES (?,?,?,?,?)",
                     (acct, f"Synthetic Customer {i + 1}", area, pin, ("basic", "plus", "max")[i % 3]))
        conn.execute("INSERT OR IGNORE INTO bills VALUES (?,?,?,?,?)",
                     (acct, prev + bump, prev, 10 + i, REASONS[i % 4]))
    conn.execute("INSERT OR IGNORE INTO outages VALUES ('Northgate', 'fiber_cut', 3)")
    conn.execute("INSERT OR IGNORE INTO outages VALUES ('Riverside', 'power_failure', 2)")
    # One slot already taken, so "slot not available" can be shown: Hillcrest, Monday morning.
    conn.execute("INSERT OR IGNORE INTO bookings (account_id, area, slot) VALUES ('10009', 'Hillcrest', 'mon-morning')")
    conn.close()
