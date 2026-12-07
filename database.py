"""SQLite database helpers for the Coffee Rating Application.

Handles schema initialization, one-time seeding of default coffees,
and per-request database connections using parameterized queries only.
"""

import os
import sqlite3

# Default coffees seeded only when the items table is empty.
SEED_COFFEES = (
    "Filter Coffee",
    "Espresso",
    "Cappuccino",
    "Latte",
    "Flat White",
    "Cold Brew",
)

# Default database location sits next to app.py.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "coffee.db")


def get_db_path() -> str:
    """Return the database file path from COFFEE_DB or fall back to coffee.db."""
    return os.environ.get("COFFEE_DB") or DEFAULT_DB_PATH


def get_connection() -> sqlite3.Connection:
    """Open a new SQLite connection for a single request.

    Using a 30-second timeout and WAL journal mode prevents 'database is locked'
    errors when many rapid or concurrent vote requests arrive at the same time.
    """
    conn = sqlite3.connect(get_db_path(), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def init_db() -> None:
    """Create the items table if needed and seed the 6 coffees once."""
    db_path = get_db_path()
    db_dir = os.path.dirname(os.path.abspath(db_path))
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)

    conn = get_connection()
    try:
        # Enable Write-Ahead Logging so concurrent reads and writes do not block each other.
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                votes INTEGER NOT NULL DEFAULT 0
            )
            """
        )

        # Only seed when the table is completely empty so restarts never reset votes.
        row = conn.execute("SELECT COUNT(*) AS count FROM items").fetchone()
        if row["count"] == 0:
            conn.executemany(
                "INSERT INTO items (name, votes) VALUES (?, 0)",
                [(coffee,) for coffee in SEED_COFFEES],
            )

        conn.commit()
    finally:
        conn.close()
