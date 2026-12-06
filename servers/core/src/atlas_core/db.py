"""Small, deterministic SQLite seed for the Atlas Corp domain.

The database is read-only reference data, rebuilt from SEED on every start, so
every replica holds identical rows. Anything a call can change (baskets,
tickets) lives in Redis instead, so it is shared by every replica.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE employees (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, department TEXT NOT NULL, title TEXT NOT NULL
);
CREATE TABLE training_batches (
    id TEXT PRIMARY KEY, course TEXT NOT NULL, starts_on TEXT NOT NULL, seats INTEGER NOT NULL
);
CREATE TABLE assets (
    sku TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL, unit_cost INTEGER NOT NULL
);
"""

SEED = {
    "employees": [
        ("E001", "Asha Rao", "Engineering", "Platform Engineer"),
        ("E002", "Vikram Shah", "Engineering", "SRE"),
        ("E003", "Meera Iyer", "Sales", "Account Executive"),
        ("E004", "Rohan Das", "HR", "People Partner"),
        ("E005", "Nisha Kapoor", "Finance", "Analyst"),
    ],
    "training_batches": [
        ("B-MCP-01", "Advanced Enterprise MCP", "2027-01-11", 20),
        ("B-SEC-02", "Secure Agent Design", "2027-02-01", 15),
    ],
    "assets": [
        ("LAP-14", "Laptop 14in", "hardware", 95000),
        ("MON-27", "Monitor 27in", "hardware", 22000),
        ("HDS-01", "Headset", "accessory", 6000),
        ("LIC-IDE", "IDE licence (1 yr)", "software", 18000),
    ],
}


def build_database(path: Path) -> None:
    """(Re)create the SQLite file at `path` from SEED."""
    path.unlink(missing_ok=True)
    with sqlite3.connect(path) as conn:
        conn.executescript(SCHEMA)
        conn.executemany("INSERT INTO employees VALUES (?, ?, ?, ?)", SEED["employees"])
        conn.executemany("INSERT INTO training_batches VALUES (?, ?, ?, ?)", SEED["training_batches"])
        conn.executemany("INSERT INTO assets VALUES (?, ?, ?, ?)", SEED["assets"])


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn
