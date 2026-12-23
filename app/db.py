"""SQLite schema and synthetic seed data. Corvanet is an invented provider. No real people."""
import hashlib
import hmac
import os
import secrets
import sqlite3

from .nlu import DAY_ORDER

AREAS = ("Northgate", "Riverside", "Hillcrest", "Lakeview", "Eastfield", "Oldtown")
PERIODS = ("morning", "afternoon", "evening")
SLOT_KEYS = tuple(f"{d}-{p}" for d in DAY_ORDER for p in PERIODS)

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (account_id TEXT PRIMARY KEY, name TEXT, area TEXT, plan TEXT,
  pin_salt BLOB NOT NULL, pin_hash BLOB NOT NULL, pin_failures INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS outages (area TEXT PRIMARY KEY, cause TEXT, eta_hours INTEGER);
CREATE TABLE IF NOT EXISTS bills (account_id TEXT PRIMARY KEY, amount REAL, prev_amount REAL, due_day INTEGER, reason TEXT);
CREATE TABLE IF NOT EXISTS bookings (
  id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT NOT NULL UNIQUE, area TEXT NOT NULL, slot TEXT NOT NULL,
  UNIQUE (area, slot));
"""
MAX_PIN_FAILURES = 5  # wrong PINs per account, across calls, before a person must take over
DEMO_PEPPER = "demo-only-pepper"
REASONS = ("none", "plan_change", "late_fee", "promo_ended")


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def hash_pin(pin: str, salt: bytes) -> bytes:
    """Salted scrypt over a keyed hash. There are only 10,000 PINs, so anyone holding both the database
    and PIN_PEPPER can still find them all. The key helps only while it is stored somewhere else."""
    pepper = os.environ.get("PIN_PEPPER", DEMO_PEPPER).encode()
    keyed = hmac.new(pepper, pin.encode(), hashlib.sha256).digest()
    return hashlib.scrypt(keyed, salt=salt, n=2**12, r=8, p=1)


def pin_matches(pin: str, salt: bytes, stored: bytes) -> bool:
    return hmac.compare_digest(hash_pin(pin, salt), stored)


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
        salt = secrets.token_bytes(16)
        prev = 40.0 + 5 * (i % 4)
        bump = (0.0, 10.0, 7.5, 15.0)[i % 4]
        conn.execute("INSERT OR IGNORE INTO accounts VALUES (?,?,?,?,?,?,0)",
                     (acct, f"Synthetic Customer {i + 1}", area, ("basic", "plus", "max")[i % 3], salt, hash_pin(pin, salt)))
        conn.execute("INSERT OR IGNORE INTO bills VALUES (?,?,?,?,?)",
                     (acct, prev + bump, prev, 10 + i, REASONS[i % 4]))
    conn.execute("INSERT OR IGNORE INTO outages VALUES ('Northgate', 'fiber_cut', 3)")
    conn.execute("INSERT OR IGNORE INTO outages VALUES ('Riverside', 'power_failure', 2)")
    # One slot already taken, so "slot not available" can be shown: Hillcrest, Monday morning.
    conn.execute("INSERT OR IGNORE INTO bookings (account_id, area, slot) VALUES ('10009', 'Hillcrest', 'mon-morning')")
    conn.close()
