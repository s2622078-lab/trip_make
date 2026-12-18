"""SQLite database configuration, connection helpers, and schema migrations."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from backend.config import SHARE_CODE_ALPHABET, generate_share_code

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def get_data_dir() -> Path:
    """Resolve the active data directory from TRIP_MAKE_DATA_DIR or default ./data."""
    raw = os.environ.get("TRIP_MAKE_DATA_DIR")
    if raw:
        return Path(raw).expanduser().resolve()
    return PROJECT_ROOT / "data"


def get_db_path() -> Path:
    """Return the SQLite database file path."""
    return get_data_dir() / "trip_make.db"


def get_uploads_dir() -> Path:
    """Return the uploaded photo directory path."""
    return get_data_dir() / "uploads"


def get_connection() -> sqlite3.Connection:
    """Open a SQLite connection configured with row dict access and foreign keys."""
    data_dir = get_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(get_db_path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    """Context manager that commits on success, rolls back on error, and closes."""
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS trips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    share_id TEXT UNIQUE,
    share_code TEXT UNIQUE,
    title TEXT NOT NULL,
    origin TEXT NOT NULL DEFAULT '',
    destination TEXT NOT NULL DEFAULT '',
    start_window TEXT NOT NULL,
    end_window TEXT NOT NULL,
    nights INTEGER NOT NULL CHECK(nights >= 1),
    must_include_date TEXT,
    confirmed_start_date TEXT,
    budget INTEGER NOT NULL DEFAULT 0 CHECK(budget >= 0),
    status TEXT NOT NULL DEFAULT '計画中' CHECK(status IN ('計画中', '旅行中', '完了済み')),
    header_photo_id INTEGER,
    estimated_flight_price INTEGER,
    flight_search_results TEXT,
    flight_searched_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS date_candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    transport_cost INTEGER CHECK(transport_cost IS NULL OR transport_cost >= 0),
    lodging_cost INTEGER CHECK(lodging_cost IS NULL OR lodging_cost >= 0),
    memo TEXT NOT NULL DEFAULT '',
    UNIQUE(trip_id, start_date, end_date)
);

CREATE TABLE IF NOT EXISTS wish_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    category TEXT NOT NULL CHECK(category IN ('場所', '食', '体験', '宿')),
    name TEXT NOT NULL,
    area TEXT NOT NULL DEFAULT '',
    budget_tier TEXT NOT NULL DEFAULT '安い' CHECK(budget_tier IN ('無料', '安い', '高め')),
    url TEXT NOT NULL DEFAULT '',
    estimated_cost INTEGER NOT NULL DEFAULT 0 CHECK(estimated_cost >= 0),
    assigned_day INTEGER CHECK(assigned_day IS NULL OR assigned_day >= 1),
    memo TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    type TEXT NOT NULL CHECK(type IN ('飛行機', '新幹線', '宿', '食事', 'その他')),
    title TEXT NOT NULL,
    cost INTEGER NOT NULL DEFAULT 0 CHECK(cost >= 0),
    booking_url TEXT NOT NULL DEFAULT '',
    memo TEXT NOT NULL DEFAULT '',
    date TEXT,
    day_number INTEGER CHECK(day_number IS NULL OR day_number >= 1),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    day_number INTEGER CHECK(day_number IS NULL OR day_number >= 1),
    file_path TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    latitude REAL,
    longitude REAL,
    taken_at TEXT,
    detected_region_code TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS visited_regions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL DEFAULT 'local',
    region_code TEXT NOT NULL,
    region_name TEXT NOT NULL,
    trip_id INTEGER REFERENCES trips(id) ON DELETE SET NULL,
    source TEXT NOT NULL CHECK(source IN ('exif', 'manual')),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(user_id, region_code, trip_id)
);

CREATE TABLE IF NOT EXISTS trip_members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'メンバー' CHECK(role IN ('幹事', 'メンバー')),
    joined_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(trip_id, name)
);

CREATE TABLE IF NOT EXISTS trip_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    author_name TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS collages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    subtitle TEXT NOT NULL DEFAULT '',
    template TEXT NOT NULL DEFAULT 'grid',
    theme TEXT NOT NULL DEFAULT 'cream',
    file_path TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS app_users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    username_key TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS app_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS user_trips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
    share_code TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(user_id, share_code)
);

CREATE INDEX IF NOT EXISTS idx_user_trips_user_id ON user_trips(user_id);
CREATE INDEX IF NOT EXISTS idx_user_trips_share_code ON user_trips(share_code);
"""


def _migrate_trips_and_members(conn: sqlite3.Connection) -> None:
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(trips)").fetchall()}
    if not cols:
        return
    if "status" not in cols:
        conn.execute(
            "ALTER TABLE trips ADD COLUMN status TEXT NOT NULL DEFAULT '計画中'"
        )
    if "share_id" not in cols:
        conn.execute("ALTER TABLE trips ADD COLUMN share_id TEXT")
    if "share_code" not in cols:
        conn.execute("ALTER TABLE trips ADD COLUMN share_code TEXT")
    if "header_photo_id" not in cols:
        conn.execute("ALTER TABLE trips ADD COLUMN header_photo_id INTEGER")
    if "estimated_flight_price" not in cols:
        conn.execute("ALTER TABLE trips ADD COLUMN estimated_flight_price INTEGER")
    if "flight_search_results" not in cols:
        conn.execute("ALTER TABLE trips ADD COLUMN flight_search_results TEXT")
    if "flight_searched_at" not in cols:
        conn.execute("ALTER TABLE trips ADD COLUMN flight_searched_at TEXT")

    member_cols = {
    r["name"] for r in conn.execute("PRAGMA table_info(trip_members)").fetchall()
    }
    for col_name, col_def in [
        ("origin", "TEXT"),
        ("budget", "INTEGER"),
        ("estimated_flight_price", "INTEGER"),
        ("flight_search_results", "TEXT"),
        ("flight_searched_at", "TEXT"),
    ]:
        if col_name not in member_cols:
            conn.execute(f"ALTER TABLE trip_members ADD COLUMN {col_name} {col_def}")

    rows = conn.execute(
        "SELECT id, share_id, share_code FROM trips"
    ).fetchall()
    for row in rows:
        sid = (row["share_id"] or "").strip()
        scode = (row["share_code"] or "").strip()
        unified = scode or sid.upper()
        while not unified or conn.execute(
            "SELECT 1 FROM trips WHERE (share_code = ? OR share_id = ?) AND id != ?",
            (unified, unified, row["id"]),
        ).fetchone():
            unified = generate_share_code()
        if scode != unified or sid != unified:
            conn.execute(
                "UPDATE trips SET share_code = ?, share_id = ? WHERE id = ?",
                (unified, unified, row["id"]),
            )

    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_trips_share_code "
        "ON trips(share_code) WHERE share_code IS NOT NULL"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_trips_share_id "
        "ON trips(share_id) WHERE share_id IS NOT NULL"
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO trip_members (trip_id, name, role)
        SELECT t.id, '自分', '幹事'
        FROM trips t
        WHERE NOT EXISTS (
            SELECT 1 FROM trip_members m WHERE m.trip_id = t.id
        )
        """
    )


def init_db() -> None:
    """Create data/upload directories and initialize/migrate all tables without seeding mock data."""
    get_data_dir().mkdir(parents=True, exist_ok=True)
    get_uploads_dir().mkdir(parents=True, exist_ok=True)
    with db_session() as conn:
        conn.executescript(SCHEMA_SQL)
        _migrate_trips_and_members(conn)


__all__ = [
    "SHARE_CODE_ALPHABET",
    "db_session",
    "generate_share_code",
    "get_connection",
    "get_data_dir",
    "get_db_path",
    "get_uploads_dir",
    "init_db",
]
