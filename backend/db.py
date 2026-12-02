"""UnderCover's SQLite database, seeded from data/ when it is new."""

import json
import os
import sqlite3
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS handlers (handler_id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS customers (customer_id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS policies (policy_id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS claims (
    claim_id TEXT PRIMARY KEY,
    position INTEGER NOT NULL,
    status TEXT NOT NULL,
    data TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS decisions (
    claim_id TEXT PRIMARY KEY REFERENCES claims,
    decision TEXT NOT NULL,
    payout REAL NOT NULL,
    reason TEXT NOT NULL,
    policy_section TEXT NOT NULL,
    decided_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS payments (
    claim_id TEXT PRIMARY KEY REFERENCES claims,
    amount REAL NOT NULL,
    paid_at TEXT NOT NULL,
    signed_off_by TEXT REFERENCES handlers
);
CREATE TABLE IF NOT EXISTS runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    cap INTEGER NOT NULL,
    todos TEXT NOT NULL DEFAULT '[]',
    summary TEXT,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id TEXT NOT NULL REFERENCES claims,
    thread_id TEXT NOT NULL,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL
);
"""


def path() -> Path:
    """Return the database file: UNDERCOVER_DB, or undercover.db at the root."""
    return Path(os.getenv("UNDERCOVER_DB", str(ROOT / "undercover.db")))


def connect() -> sqlite3.Connection:
    """Open the database, with rows that read like dictionaries."""
    conn = sqlite3.connect(path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # SQLite checks the REFERENCES in the tables only when this is switched on.
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def load(name: str) -> Any:
    """Read one of the business data files."""
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def init() -> None:
    """Create the tables, and seed them from data/ if the database is new."""
    conn = connect()
    with conn:
        conn.executescript(SCHEMA)
        add_attempts(conn)
        if conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0] == 0:
            seed(conn)
    conn.close()


def add_attempts(conn: sqlite3.Connection) -> None:
    """Give a database from the pilot the attempts column the harness counts.

    CREATE TABLE IF NOT EXISTS leaves an existing table as it is, so a database
    made before this column existed needs it added. Every claim that has left
    the queue was started at least once, so it counts one attempt.
    """
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(claims)")}
    if "attempts" not in columns:
        conn.execute(
            "ALTER TABLE claims ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0"
        )
        conn.execute("UPDATE claims SET attempts = 1 WHERE status != 'waiting'")


def seed(conn: sqlite3.Connection) -> None:
    """Load the company, handlers, customers, policies and the claims queue."""
    company = json.dumps(load("company.json"))
    conn.execute("INSERT INTO settings VALUES ('company', ?)", (company,))
    conn.executemany(
        "INSERT INTO handlers VALUES (?, ?)",
        [(h["handler_id"], json.dumps(h)) for h in load("handlers.json")],
    )
    conn.executemany(
        "INSERT INTO customers VALUES (?, ?)",
        [(c["customer_id"], json.dumps(c)) for c in load("customers.json")],
    )
    conn.executemany(
        "INSERT INTO policies VALUES (?, ?)",
        [(p["policy_id"], json.dumps(p)) for p in load("policies.json")],
    )
    conn.executemany(
        "INSERT INTO claims (claim_id, position, status, data)"
        " VALUES (?, ?, 'waiting', ?)",
        [(c["claim_id"], i, json.dumps(c)) for i, c in enumerate(load("claims.json"))],
    )
