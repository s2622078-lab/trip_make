"""Unified storage repository supporting both local SQLite and Supabase (PostgREST + Storage)."""

from __future__ import annotations

import json
import re
import threading
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from backend.config import SupabaseSettings, generate_share_code, get_supabase_settings
from backend.db import db_session, get_db_path, get_uploads_dir, init_db

SAFE_SHARE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")
_SQLITE_INIT_LOCK = threading.Lock()
_SQLITE_INITIALIZED_PATHS: set[str] = set()
_SUPABASE_CLIENT_LOCK = threading.Lock()
_SUPABASE_POOLED_CLIENTS: dict[tuple[str, str], httpx.Client] = {}


def _get_pooled_supabase_client(settings: SupabaseSettings) -> httpx.Client:
    key = (settings.url, settings.key)
    with _SUPABASE_CLIENT_LOCK:
        client = _SUPABASE_POOLED_CLIENTS.get(key)
        if client is None or client.is_closed:
            client = httpx.Client(
                timeout=30.0,
                limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
            )
            _SUPABASE_POOLED_CLIENTS[key] = client
        return client


def _reset_pooled_supabase_client(settings: SupabaseSettings) -> None:
    key = (settings.url, settings.key)
    with _SUPABASE_CLIENT_LOCK:
        old = _SUPABASE_POOLED_CLIENTS.pop(key, None)
    if old is not None and not old.is_closed:
        try:
            old.close()
        except Exception:
            pass


class StorageRepositoryError(RuntimeError):
    """Raised when an upstream storage operation (e.g. Supabase REST/Storage) fails."""


def _normalize_trip_row(row: dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    code = (d.get("share_code") or d.get("share_id") or "").strip()
    d["share_code"] = code
    d["share_id"] = (d.get("share_id") or code).strip()
    d.setdefault("header_photo_id", None)
    d.setdefault("header_image_url", None)
    d.setdefault("estimated_flight_price", None)
    raw_flight = d.get("flight_search_results")
    if isinstance(raw_flight, str):
        try:
            d["flight_search_results"] = json.loads(raw_flight)
        except Exception:
            d["flight_search_results"] = None
    else:
        d.setdefault("flight_search_results", raw_flight)
    d.setdefault("flight_searched_at", None)
    return d


def _header_image_url(trip_id: int, file_path: str | None) -> str | None:
    if not file_path:
        return None
    return f"/api/uploads/{trip_id}/{Path(file_path).name}"


def _sort_wish_items(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        rows,
        key=lambda r: (
            r["assigned_day"] if r.get("assigned_day") is not None else 9999,
            r.get("area") or "",
            -int(r["id"]),
        ),
    )


def _sort_bookings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        rows,
        key=lambda r: (
            r["day_number"] if r.get("day_number") is not None else 9999,
            r.get("date") or "9999-12-31",
            -int(r["id"]),
        ),
    )


def _sort_photos(rows: list[dict[str, Any]], filtered_day: bool) -> list[dict[str, Any]]:
    if filtered_day:
        return sorted(rows, key=lambda r: -int(r["id"]))
    return sorted(
        rows,
        key=lambda r: (
            r["day_number"] if r.get("day_number") is not None else 9999,
            -int(r["id"]),
        ),
    )


class SqliteRepository:
    """Local SQLite + filesystem implementation."""

    mode = "sqlite"

    def __init__(self) -> None:
        db_path = get_db_path()
        key = str(db_path.resolve())
        with _SQLITE_INIT_LOCK:
            if key not in _SQLITE_INITIALIZED_PATHS or not db_path.is_file():
                init_db()
                _SQLITE_INITIALIZED_PATHS.add(key)

    # --- Trips ---
    def _attach_headers(self, conn, trips: list[dict[str, Any]]) -> list[dict[str, Any]]:
        header_ids = sorted(
            {int(t["header_photo_id"]) for t in trips if t.get("header_photo_id") is not None}
        )
        if not header_ids:
            return trips
        placeholders = ",".join("?" for _ in header_ids)
        photo_rows = conn.execute(
            f"SELECT id, trip_id, file_path FROM photos WHERE id IN ({placeholders})",
            tuple(header_ids),
        ).fetchall()
        by_pair = {(int(r["id"]), int(r["trip_id"])): r["file_path"] for r in photo_rows}
        for t in trips:
            hid = t.get("header_photo_id")
            if hid is None:
                t["header_image_url"] = None
                continue
            fpath = by_pair.get((int(hid), int(t["id"])))
            if fpath:
                t["header_image_url"] = _header_image_url(int(t["id"]), fpath)
            else:
                t["header_photo_id"] = None
                t["header_image_url"] = None
        return trips

    def list_trips(self, share_ids: list[str] | None = None) -> list[dict[str, Any]]:
        with db_session() as conn:
            if share_ids is not None:
                clean = [s.strip().upper() for s in share_ids if s and s.strip()]
                if not clean:
                    return []
                placeholders = ",".join("?" for _ in clean)
                rows = conn.execute(
                    f"""
                    SELECT * FROM trips
                    WHERE UPPER(COALESCE(share_code, '')) IN ({placeholders})
                       OR UPPER(COALESCE(share_id, '')) IN ({placeholders})
                    ORDER BY created_at DESC, id DESC
                    """,
                    tuple(clean) + tuple(clean),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM trips ORDER BY created_at DESC, id DESC"
                ).fetchall()
            return self._attach_headers(conn, [_normalize_trip_row(dict(r)) for r in rows])

    def get_trip(self, trip_id: int) -> dict[str, Any] | None:
        with db_session() as conn:
            row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
            if not row:
                return None
            return self._attach_headers(conn, [_normalize_trip_row(dict(row))])[0]

    def get_trip_by_share_id(self, share_id: str) -> dict[str, Any] | None:
        clean = share_id.strip()
        if not clean:
            return None
        upper = clean.upper()
        with db_session() as conn:
            row = conn.execute(
                """
                SELECT * FROM trips
                WHERE UPPER(COALESCE(share_code, '')) = ?
                   OR UPPER(COALESCE(share_id, '')) = ?
                LIMIT 1
                """,
                (upper, upper),
            ).fetchone()
            if not row:
                return None
            return self._attach_headers(conn, [_normalize_trip_row(dict(row))])[0]

    def ensure_share_code(self, trip_id: int) -> str:
        with db_session() as conn:
            row = conn.execute(
                "SELECT id, share_code, share_id FROM trips WHERE id = ?", (trip_id,)
            ).fetchone()
            if not row:
                return ""
            code = (row["share_code"] or row["share_id"] or "").strip()
            if code:
                if row["share_code"] != code or row["share_id"] != code:
                    conn.execute(
                        "UPDATE trips SET share_code = ?, share_id = ? WHERE id = ?",
                        (code, code, trip_id),
                    )
                return code
            while True:
                cand = generate_share_code()
                if not conn.execute(
                    "SELECT 1 FROM trips WHERE share_code = ? OR share_id = ?",
                    (cand, cand),
                ).fetchone():
                    conn.execute(
                        "UPDATE trips SET share_code = ?, share_id = ? WHERE id = ?",
                        (cand, cand, trip_id),
                    )
                    return cand

    def create_trip(self, data: dict[str, Any]) -> dict[str, Any]:
        with db_session() as conn:
            code = (data.get("share_code") or data.get("share_id") or "").strip().upper()
            while not code or conn.execute(
                "SELECT 1 FROM trips WHERE UPPER(COALESCE(share_code, '')) = ? OR UPPER(COALESCE(share_id, '')) = ?",
                (code, code),
            ).fetchone():
                code = generate_share_code()

            cur = conn.execute(
                """
                INSERT INTO trips (
                    share_id, share_code, title, origin, destination, start_window, end_window,
                    nights, must_include_date, confirmed_start_date, budget, status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    code,
                    code,
                    data["title"],
                    data["origin"],
                    data["destination"],
                    data["start_window"],
                    data["end_window"],
                    data["nights"],
                    data.get("must_include_date"),
                    data.get("confirmed_start_date"),
                    data["budget"],
                    data.get("status", "計画中"),
                ),
            )
            trip_id = cur.lastrowid
            conn.execute(
                "INSERT OR IGNORE INTO trip_members (trip_id, name, role) VALUES (?, '自分', '幹事')",
                (trip_id,),
            )
            row = conn.execute(
                "SELECT * FROM trips WHERE id = ?", (trip_id,)
            ).fetchone()
            return _normalize_trip_row(dict(row))

    def update_trip(self, trip_id: int, data: dict[str, Any]) -> dict[str, Any]:
        with db_session() as conn:
            cur_row = conn.execute(
                "SELECT header_photo_id, estimated_flight_price FROM trips WHERE id = ?",
                (trip_id,),
            ).fetchone()
            if "header_photo_id" in data:
                header_photo_id = data["header_photo_id"]
            else:
                header_photo_id = cur_row["header_photo_id"] if cur_row else None
            if "estimated_flight_price" in data:
                est_flight = data["estimated_flight_price"]
            else:
                est_flight = cur_row["estimated_flight_price"] if cur_row else None
            conn.execute(
                """
                UPDATE trips
                SET title = ?, origin = ?, destination = ?, start_window = ?, end_window = ?,
                    nights = ?, must_include_date = ?, confirmed_start_date = ?, budget = ?, status = ?,
                    header_photo_id = ?, estimated_flight_price = ?
                WHERE id = ?
                """,
                (
                    data["title"],
                    data["origin"],
                    data["destination"],
                    data["start_window"],
                    data["end_window"],
                    data["nights"],
                    data.get("must_include_date"),
                    data.get("confirmed_start_date"),
                    data["budget"],
                    data["status"],
                    header_photo_id,
                    est_flight,
                    trip_id,
                ),
            )
            row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
            return self._attach_headers(conn, [_normalize_trip_row(dict(row))])[0]

    def save_flight_search(
        self,
        trip_id: int,
        results: dict[str, Any],
        searched_at: str,
    ) -> dict[str, Any]:
        with db_session() as conn:
            conn.execute(
                "UPDATE trips SET flight_search_results = ?, flight_searched_at = ? WHERE id = ?",
                (json.dumps(results, ensure_ascii=False), searched_at, trip_id),
            )
            row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
            return self._attach_headers(conn, [_normalize_trip_row(dict(row))])[0]

    def delete_trip(self, trip_id: int) -> None:
        with db_session() as conn:
            photo_rows = conn.execute(
                "SELECT file_path FROM photos WHERE trip_id = ?", (trip_id,)
            ).fetchall()
            collage_rows = conn.execute(
                "SELECT file_path FROM collages WHERE trip_id = ?", (trip_id,)
            ).fetchall()
            conn.execute("DELETE FROM trips WHERE id = ?", (trip_id,))

        uploads_dir = get_uploads_dir()
        for pr in list(photo_rows) + list(collage_rows):
            fp = uploads_dir / pr["file_path"]
            if fp.exists() and fp.is_file():
                fp.unlink()

    # --- Date Candidates ---
    def list_date_candidates(self, trip_id: int) -> list[dict[str, Any]]:
        with db_session() as conn:
            rows = conn.execute(
                "SELECT * FROM date_candidates WHERE trip_id = ?", (trip_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_date_candidate(self, trip_id: int, data: dict[str, Any]) -> dict[str, Any]:
        with db_session() as conn:
            conn.execute(
                """
                INSERT INTO date_candidates (trip_id, start_date, end_date, transport_cost, lodging_cost, memo)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(trip_id, start_date, end_date) DO UPDATE SET
                    transport_cost = excluded.transport_cost,
                    lodging_cost = excluded.lodging_cost,
                    memo = excluded.memo
                """,
                (
                    trip_id,
                    data["start_date"],
                    data["end_date"],
                    data.get("transport_cost"),
                    data.get("lodging_cost"),
                    data.get("memo", ""),
                ),
            )
            row = conn.execute(
                """
                SELECT * FROM date_candidates
                WHERE trip_id = ? AND start_date = ? AND end_date = ?
                """,
                (trip_id, data["start_date"], data["end_date"]),
            ).fetchone()
            return dict(row)

    # --- Wish Items ---
    def list_wish_items(self, trip_id: int) -> list[dict[str, Any]]:
        with db_session() as conn:
            rows = conn.execute(
                "SELECT * FROM wish_items WHERE trip_id = ?", (trip_id,)
            ).fetchall()
            return _sort_wish_items([dict(r) for r in rows])

    def get_wish_item(self, item_id: int) -> dict[str, Any] | None:
        with db_session() as conn:
            row = conn.execute(
                "SELECT * FROM wish_items WHERE id = ?", (item_id,)
            ).fetchone()
            return dict(row) if row else None

    def create_wish_item(self, trip_id: int, data: dict[str, Any]) -> dict[str, Any]:
        with db_session() as conn:
            cur = conn.execute(
                """
                INSERT INTO wish_items (
                    trip_id, category, name, area, budget_tier, url,
                    estimated_cost, assigned_day, memo
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trip_id,
                    data["category"],
                    data["name"],
                    data["area"],
                    data["budget_tier"],
                    data["url"],
                    data["estimated_cost"],
                    data.get("assigned_day"),
                    data["memo"],
                ),
            )
            row = conn.execute(
                "SELECT * FROM wish_items WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return dict(row)

    def update_wish_item(self, item_id: int, data: dict[str, Any]) -> dict[str, Any]:
        with db_session() as conn:
            conn.execute(
                """
                UPDATE wish_items
                SET category = ?, name = ?, area = ?, budget_tier = ?, url = ?,
                    estimated_cost = ?, assigned_day = ?, memo = ?
                WHERE id = ?
                """,
                (
                    data["category"],
                    data["name"],
                    data["area"],
                    data["budget_tier"],
                    data["url"],
                    data["estimated_cost"],
                    data.get("assigned_day"),
                    data["memo"],
                    item_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM wish_items WHERE id = ?", (item_id,)
            ).fetchone()
            return dict(row)

    def delete_wish_item(self, item_id: int) -> None:
        with db_session() as conn:
            conn.execute("DELETE FROM wish_items WHERE id = ?", (item_id,))

    # --- Bookings ---
    def list_bookings(self, trip_id: int) -> list[dict[str, Any]]:
        with db_session() as conn:
            rows = conn.execute(
                "SELECT * FROM bookings WHERE trip_id = ?", (trip_id,)
            ).fetchall()
            return _sort_bookings([dict(r) for r in rows])

    def get_booking(self, booking_id: int) -> dict[str, Any] | None:
        with db_session() as conn:
            row = conn.execute(
                "SELECT * FROM bookings WHERE id = ?", (booking_id,)
            ).fetchone()
            return dict(row) if row else None

    def create_booking(self, trip_id: int, data: dict[str, Any]) -> dict[str, Any]:
        with db_session() as conn:
            cur = conn.execute(
                """
                INSERT INTO bookings (
                    trip_id, type, title, cost, booking_url, memo, date, day_number
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trip_id,
                    data["type"],
                    data["title"],
                    data["cost"],
                    data["booking_url"],
                    data["memo"],
                    data.get("date"),
                    data.get("day_number"),
                ),
            )
            row = conn.execute(
                "SELECT * FROM bookings WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return dict(row)

    def update_booking(self, booking_id: int, data: dict[str, Any]) -> dict[str, Any]:
        with db_session() as conn:
            conn.execute(
                """
                UPDATE bookings
                SET type = ?, title = ?, cost = ?, booking_url = ?, memo = ?, date = ?, day_number = ?
                WHERE id = ?
                """,
                (
                    data["type"],
                    data["title"],
                    data["cost"],
                    data["booking_url"],
                    data["memo"],
                    data.get("date"),
                    data.get("day_number"),
                    booking_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM bookings WHERE id = ?", (booking_id,)
            ).fetchone()
            return dict(row)

    def delete_booking(self, booking_id: int) -> None:
        with db_session() as conn:
            conn.execute("DELETE FROM bookings WHERE id = ?", (booking_id,))

    # --- Photos ---
    def list_photos(
        self, trip_id: int, day_number: int | None = None
    ) -> list[dict[str, Any]]:
        with db_session() as conn:
            if day_number is not None:
                rows = conn.execute(
                    "SELECT * FROM photos WHERE trip_id = ? AND day_number = ?",
                    (trip_id, day_number),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM photos WHERE trip_id = ?", (trip_id,)
                ).fetchall()
            return _sort_photos([dict(r) for r in rows], filtered_day=day_number is not None)

    def get_photo(self, photo_id: int) -> dict[str, Any] | None:
        with db_session() as conn:
            row = conn.execute(
                "SELECT * FROM photos WHERE id = ?", (photo_id,)
            ).fetchone()
            return dict(row) if row else None

    def save_photo(
        self,
        trip_id: int,
        day_number: int | None,
        orig_name: str,
        ext: str,
        content_type: str,
        raw_bytes: bytes,
        exif: dict[str, Any],
        detected_code: str | None,
    ) -> dict[str, Any]:
        del content_type
        trip_dir = get_uploads_dir() / str(trip_id)
        trip_dir.mkdir(parents=True, exist_ok=True)
        unique_name = f"{uuid.uuid4().hex}{ext}"
        dest_path = trip_dir / unique_name
        dest_path.write_bytes(raw_bytes)
        rel_path = f"{trip_id}/{unique_name}"

        with db_session() as conn:
            cur = conn.execute(
                """
                INSERT INTO photos (
                    trip_id, day_number, file_path, original_filename,
                    latitude, longitude, taken_at, detected_region_code
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trip_id,
                    day_number,
                    rel_path,
                    orig_name,
                    exif.get("latitude"),
                    exif.get("longitude"),
                    exif.get("taken_at"),
                    detected_code,
                ),
            )
            row = conn.execute(
                "SELECT * FROM photos WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return dict(row)

    def read_photo_bytes(self, rel_path: str) -> bytes | None:
        uploads_root = get_uploads_dir().resolve()
        target = (uploads_root / rel_path).resolve()
        if uploads_root not in target.parents or not target.is_file():
            return None
        return target.read_bytes()

    def delete_photo(self, photo_id: int) -> None:
        with db_session() as conn:
            row = conn.execute(
                "SELECT * FROM photos WHERE id = ?", (photo_id,)
            ).fetchone()
            if not row:
                return
            file_path = get_uploads_dir() / row["file_path"]
            conn.execute(
                "UPDATE trips SET header_photo_id = NULL WHERE header_photo_id = ?",
                (photo_id,),
            )
            conn.execute("DELETE FROM photos WHERE id = ?", (photo_id,))
        if file_path.exists() and file_path.is_file():
            file_path.unlink()

    # --- Saved Collages ---
    def list_collages(self, trip_id: int) -> list[dict[str, Any]]:
        with db_session() as conn:
            rows = conn.execute(
                "SELECT * FROM collages WHERE trip_id = ? ORDER BY id DESC",
                (trip_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_collage(self, collage_id: int) -> dict[str, Any] | None:
        with db_session() as conn:
            row = conn.execute(
                "SELECT * FROM collages WHERE id = ?", (collage_id,)
            ).fetchone()
            return dict(row) if row else None

    def save_collage(
        self,
        trip_id: int,
        title: str,
        subtitle: str,
        template: str,
        theme: str,
        raw_bytes: bytes,
    ) -> dict[str, Any]:
        trip_dir = get_uploads_dir() / str(trip_id)
        trip_dir.mkdir(parents=True, exist_ok=True)
        unique_name = f"collage_{uuid.uuid4().hex}.png"
        dest_path = trip_dir / unique_name
        dest_path.write_bytes(raw_bytes)
        rel_path = f"{trip_id}/{unique_name}"

        with db_session() as conn:
            cur = conn.execute(
                """
                INSERT INTO collages (trip_id, title, subtitle, template, theme, file_path)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (trip_id, title, subtitle, template, theme, rel_path),
            )
            row = conn.execute(
                "SELECT * FROM collages WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return dict(row)

    def delete_collage(self, collage_id: int) -> None:
        with db_session() as conn:
            row = conn.execute(
                "SELECT * FROM collages WHERE id = ?", (collage_id,)
            ).fetchone()
            if not row:
                return
            file_path = get_uploads_dir() / row["file_path"]
            conn.execute("DELETE FROM collages WHERE id = ?", (collage_id,))
        if file_path.exists() and file_path.is_file():
            file_path.unlink()

    # --- Visited Regions ---
    def list_visited_regions(
        self,
        trip_id: int | None = None,
        allowed_trip_ids: list[int] | None = None,
    ) -> list[dict[str, Any]]:
        with db_session() as conn:
            if trip_id is not None:
                rows = conn.execute(
                    "SELECT * FROM visited_regions WHERE trip_id = ? ORDER BY region_code ASC, id DESC",
                    (trip_id,),
                ).fetchall()
            elif allowed_trip_ids is not None:
                if not allowed_trip_ids:
                    return []
                placeholders = ",".join("?" for _ in allowed_trip_ids)
                rows = conn.execute(
                    f"SELECT * FROM visited_regions WHERE trip_id IN ({placeholders}) ORDER BY region_code ASC, id DESC",
                    tuple(allowed_trip_ids),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM visited_regions ORDER BY region_code ASC, id DESC"
                ).fetchall()
            return [dict(r) for r in rows]

    def get_visited_region(self, region_id: int) -> dict[str, Any] | None:
        with db_session() as conn:
            row = conn.execute(
                "SELECT * FROM visited_regions WHERE id = ?", (region_id,)
            ).fetchone()
            return dict(row) if row else None

    def add_visited_region(
        self,
        code: str,
        name: str,
        trip_id: int | None,
        source: str = "manual",
        user_id: str = "local",
    ) -> dict[str, Any]:
        with db_session() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO visited_regions (user_id, region_code, region_name, trip_id, source)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, code, name, trip_id, source),
            )
            if trip_id is None:
                row = conn.execute(
                    """
                    SELECT * FROM visited_regions
                    WHERE user_id = ? AND region_code = ? AND trip_id IS NULL
                    ORDER BY id DESC LIMIT 1
                    """,
                    (user_id, code),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM visited_regions
                    WHERE user_id = ? AND region_code = ? AND trip_id = ?
                    ORDER BY id DESC LIMIT 1
                    """,
                    (user_id, code, trip_id),
                ).fetchone()
            return dict(row)

    def delete_visited_region(self, region_id: int) -> None:
        with db_session() as conn:
            conn.execute("DELETE FROM visited_regions WHERE id = ?", (region_id,))

    # --- Collaboration: Members & Comments ---
    def list_members(self, trip_id: int) -> list[dict[str, Any]]:
        with db_session() as conn:
            rows = conn.execute(
                "SELECT * FROM trip_members WHERE trip_id = ? ORDER BY id ASC",
                (trip_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_member(self, trip_id: int, member_id: int) -> dict[str, Any] | None:
        with db_session() as conn:
            row = conn.execute(
                "SELECT * FROM trip_members WHERE id = ? AND trip_id = ?",
                (member_id, trip_id),
            ).fetchone()
            return dict(row) if row else None

    def get_member_by_name(self, trip_id: int, name: str) -> dict[str, Any] | None:
        with db_session() as conn:
            row = conn.execute(
                "SELECT * FROM trip_members WHERE trip_id = ? AND name = ?",
                (trip_id, name),
            ).fetchone()
            return dict(row) if row else None

    def add_member(
        self,
        trip_id: int,
        name: str,
        role: str = "メンバー",
        *,
        ignore_existing: bool = False,
    ) -> dict[str, Any]:
        with db_session() as conn:
            if ignore_existing:
                conn.execute(
                    "INSERT OR IGNORE INTO trip_members (trip_id, name, role) VALUES (?, ?, ?)",
                    (trip_id, name, role),
                )
                row = conn.execute(
                    "SELECT * FROM trip_members WHERE trip_id = ? AND name = ?",
                    (trip_id, name),
                ).fetchone()
                return dict(row)
            cur = conn.execute(
                "INSERT INTO trip_members (trip_id, name, role) VALUES (?, ?, ?)",
                (trip_id, name, role),
            )
            row = conn.execute(
                "SELECT * FROM trip_members WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return dict(row)

    def update_member(self, member_id: int, name: str, role: str) -> dict[str, Any]:
        with db_session() as conn:
            conn.execute(
                "UPDATE trip_members SET name = ?, role = ? WHERE id = ?",
                (name, role, member_id),
            )
            row = conn.execute(
                "SELECT * FROM trip_members WHERE id = ?", (member_id,)
            ).fetchone()
            return dict(row)

    def update_member_plan(
        self, member_id: int, data: dict[str, Any]
    ) -> dict[str, Any]:
        fields: list[str] = []
        values: list[Any] = []
        for col in (
            "origin",
            "budget",
            "estimated_flight_price",
            "flight_search_results",
            "flight_searched_at",
        ):
            if col in data:
                val = data[col]
                if col == "flight_search_results" and isinstance(val, (dict, list)):
                    val = json.dumps(val, ensure_ascii=False)
                fields.append(f"{col} = ?")
                values.append(val)
        with db_session() as conn:
            if fields:
                values.append(member_id)
                conn.execute(
                    f"UPDATE trip_members SET {', '.join(fields)} WHERE id = ?",
                    tuple(values),
                )
            row = conn.execute(
                "SELECT * FROM trip_members WHERE id = ?", (member_id,)
            ).fetchone()
            return dict(row)

    def delete_member(self, member_id: int) -> None:
        with db_session() as conn:
            conn.execute("DELETE FROM trip_members WHERE id = ?", (member_id,))

    def list_comments(self, trip_id: int) -> list[dict[str, Any]]:
        with db_session() as conn:
            rows = conn.execute(
                "SELECT * FROM trip_comments WHERE trip_id = ? ORDER BY id ASC",
                (trip_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_comment(self, trip_id: int, comment_id: int) -> dict[str, Any] | None:
        with db_session() as conn:
            row = conn.execute(
                "SELECT * FROM trip_comments WHERE id = ? AND trip_id = ?",
                (comment_id, trip_id),
            ).fetchone()
            return dict(row) if row else None

    def add_comment(
        self, trip_id: int, author_name: str, body: str
    ) -> dict[str, Any]:
        with db_session() as conn:
            cur = conn.execute(
                "INSERT INTO trip_comments (trip_id, author_name, body) VALUES (?, ?, ?)",
                (trip_id, author_name, body),
            )
            row = conn.execute(
                "SELECT * FROM trip_comments WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return dict(row)

    def delete_comment(self, comment_id: int) -> None:
        with db_session() as conn:
            conn.execute("DELETE FROM trip_comments WHERE id = ?", (comment_id,))


class SupabaseRepository:
    """Supabase PostgreSQL (PostgREST) + Supabase Storage implementation."""

    mode = "supabase"

    def __init__(
        self,
        settings: SupabaseSettings,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.transport = transport

    def _http_request(
        self,
        method: str,
        url: str,
        *,
        timeout: float = 20.0,
        **kwargs: Any,
    ) -> httpx.Response:
        if self.transport is not None:
            with httpx.Client(timeout=timeout, transport=self.transport) as client:
                return client.request(method, url, **kwargs)
        client = _get_pooled_supabase_client(self.settings)
        try:
            return client.request(method, url, timeout=timeout, **kwargs)
        except httpx.RequestError:
            _reset_pooled_supabase_client(self.settings)
            fresh = _get_pooled_supabase_client(self.settings)
            return fresh.request(method, url, timeout=timeout, **kwargs)

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {
            "apikey": self.settings.key,
            "Authorization": f"Bearer {self.settings.key}",
        }
        if extra:
            headers.update(extra)
        return headers

    def _rest(
        self,
        method: str,
        table: str,
        *,
        params: dict[str, str] | None = None,
        json_body: Any = None,
        prefer: str | None = None,
    ) -> Any:
        extra = {"Content-Type": "application/json"}
        if prefer:
            extra["Prefer"] = prefer
        url = f"{self.settings.url}/rest/v1/{table}"
        try:
            resp = self._http_request(
                method,
                url,
                timeout=20.0,
                params=params,
                json=json_body,
                headers=self._headers(extra),
            )
        except httpx.RequestError as exc:
            raise StorageRepositoryError(
                f"Supabase ({self.settings.url}) への通信に失敗しました: {exc}"
            ) from exc

        if resp.status_code >= 400:
            raise StorageRepositoryError(
                f"Supabaseエラー ({resp.status_code}): {resp.text}"
            )
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    # --- Trips ---
    def _attach_headers(self, trips: list[dict[str, Any]]) -> list[dict[str, Any]]:
        header_ids = sorted(
            {int(t["header_photo_id"]) for t in trips if t.get("header_photo_id") is not None}
        )
        if not header_ids:
            return trips
        joined = ",".join(str(i) for i in header_ids)
        photo_rows = (
            self._rest("GET", "photos", params={"id": f"in.({joined})"}) or []
        )
        by_pair = {
            (int(r["id"]), int(r["trip_id"])): r.get("file_path") for r in photo_rows
        }
        for t in trips:
            hid = t.get("header_photo_id")
            if hid is None:
                t["header_image_url"] = None
                continue
            fpath = by_pair.get((int(hid), int(t["id"])))
            if fpath:
                t["header_image_url"] = _header_image_url(int(t["id"]), fpath)
            else:
                t["header_photo_id"] = None
                t["header_image_url"] = None
        return trips

    def list_trips(self, share_ids: list[str] | None = None) -> list[dict[str, Any]]:
        params: dict[str, str] = {"order": "created_at.desc,id.desc"}
        if share_ids is not None:
            clean = [
                s.strip().upper()
                for s in share_ids
                if s and SAFE_SHARE_ID_RE.match(s.strip())
            ]
            if not clean:
                return []
            quoted = ",".join(f'"{s}"' for s in clean)
            params["share_code"] = f"in.({quoted})"
        rows = self._rest("GET", "trips", params=params) or []
        return self._attach_headers([_normalize_trip_row(r) for r in rows])

    def get_trip(self, trip_id: int) -> dict[str, Any] | None:
        rows = self._rest("GET", "trips", params={"id": f"eq.{trip_id}", "limit": "1"})
        if not rows:
            return None
        return self._attach_headers([_normalize_trip_row(rows[0])])[0]

    def get_trip_by_share_id(self, share_id: str) -> dict[str, Any] | None:
        clean = share_id.strip()
        if not SAFE_SHARE_ID_RE.match(clean):
            return None
        upper = clean.upper()
        rows = self._rest(
            "GET", "trips", params={"share_code": f"eq.{upper}", "limit": "1"}
        )
        if not rows:
            rows = self._rest(
                "GET", "trips", params={"share_id": f"eq.{clean}", "limit": "1"}
            )
        if not rows:
            return None
        return self._attach_headers([_normalize_trip_row(rows[0])])[0]

    def ensure_share_code(self, trip_id: int) -> str:
        trip = self.get_trip(trip_id)
        if not trip:
            return ""
        code = (trip.get("share_code") or trip.get("share_id") or "").strip().upper()
        if code:
            return code
        while True:
            cand = generate_share_code()
            if self.get_trip_by_share_id(cand) is None:
                self._rest(
                    "PATCH",
                    "trips",
                    params={"id": f"eq.{trip_id}"},
                    json_body={"share_code": cand, "share_id": cand},
                )
                return cand

    def create_trip(self, data: dict[str, Any]) -> dict[str, Any]:
        code = (data.get("share_code") or data.get("share_id") or "").strip().upper()
        while not code or self.get_trip_by_share_id(code) is not None:
            code = generate_share_code()

        payload = {
            "share_id": code,
            "share_code": code,
            "title": data["title"],
            "origin": data["origin"],
            "destination": data["destination"],
            "start_window": data["start_window"],
            "end_window": data["end_window"],
            "nights": data["nights"],
            "must_include_date": data.get("must_include_date"),
            "confirmed_start_date": data.get("confirmed_start_date"),
            "budget": data["budget"],
            "status": data.get("status", "計画中"),
        }
        rows = self._rest(
            "POST", "trips", json_body=payload, prefer="return=representation"
        )
        created = _normalize_trip_row(rows[0])
        self.add_member(created["id"], "自分", "幹事", ignore_existing=True)
        return created

    def update_trip(self, trip_id: int, data: dict[str, Any]) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "title": data["title"],
            "origin": data["origin"],
            "destination": data["destination"],
            "start_window": data["start_window"],
            "end_window": data["end_window"],
            "nights": data["nights"],
            "must_include_date": data.get("must_include_date"),
            "confirmed_start_date": data.get("confirmed_start_date"),
            "budget": data["budget"],
            "status": data["status"],
        }
        if "header_photo_id" in data:
            payload["header_photo_id"] = data["header_photo_id"]
        if "estimated_flight_price" in data:
            payload["estimated_flight_price"] = data["estimated_flight_price"]
        rows = self._rest(
            "PATCH",
            "trips",
            params={"id": f"eq.{trip_id}"},
            json_body=payload,
            prefer="return=representation",
        )
        return self._attach_headers([_normalize_trip_row(rows[0])])[0]

    def save_flight_search(
        self,
        trip_id: int,
        results: dict[str, Any],
        searched_at: str,
    ) -> dict[str, Any]:
        rows = self._rest(
            "PATCH",
            "trips",
            params={"id": f"eq.{trip_id}"},
            json_body={
                "flight_search_results": results,
                "flight_searched_at": searched_at,
            },
            prefer="return=representation",
        )
        return self._attach_headers([_normalize_trip_row(rows[0])])[0]

    def delete_trip(self, trip_id: int) -> None:
        photos = self.list_photos(trip_id)
        for ph in photos:
            self._delete_storage_object(ph["file_path"])
        for col in self.list_collages(trip_id):
            self._delete_storage_object(col["file_path"])
        self._rest("DELETE", "trips", params={"id": f"eq.{trip_id}"})

    # --- Date Candidates ---
    def list_date_candidates(self, trip_id: int) -> list[dict[str, Any]]:
        return (
            self._rest(
                "GET", "date_candidates", params={"trip_id": f"eq.{trip_id}"}
            )
            or []
        )

    def upsert_date_candidate(self, trip_id: int, data: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "trip_id": trip_id,
            "start_date": data["start_date"],
            "end_date": data["end_date"],
            "transport_cost": data.get("transport_cost"),
            "lodging_cost": data.get("lodging_cost"),
            "memo": data.get("memo", ""),
        }
        rows = self._rest(
            "POST",
            "date_candidates",
            params={"on_conflict": "trip_id,start_date,end_date"},
            json_body=payload,
            prefer="resolution=merge-duplicates,return=representation",
        )
        return rows[0]

    # --- Wish Items ---
    def list_wish_items(self, trip_id: int) -> list[dict[str, Any]]:
        rows = (
            self._rest("GET", "wish_items", params={"trip_id": f"eq.{trip_id}"})
            or []
        )
        return _sort_wish_items(rows)

    def get_wish_item(self, item_id: int) -> dict[str, Any] | None:
        rows = self._rest(
            "GET", "wish_items", params={"id": f"eq.{item_id}", "limit": "1"}
        )
        return rows[0] if rows else None

    def create_wish_item(self, trip_id: int, data: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "trip_id": trip_id,
            "category": data["category"],
            "name": data["name"],
            "area": data["area"],
            "budget_tier": data["budget_tier"],
            "url": data["url"],
            "estimated_cost": data["estimated_cost"],
            "assigned_day": data.get("assigned_day"),
            "memo": data["memo"],
        }
        rows = self._rest(
            "POST", "wish_items", json_body=payload, prefer="return=representation"
        )
        return rows[0]

    def update_wish_item(self, item_id: int, data: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "category": data["category"],
            "name": data["name"],
            "area": data["area"],
            "budget_tier": data["budget_tier"],
            "url": data["url"],
            "estimated_cost": data["estimated_cost"],
            "assigned_day": data.get("assigned_day"),
            "memo": data["memo"],
        }
        rows = self._rest(
            "PATCH",
            "wish_items",
            params={"id": f"eq.{item_id}"},
            json_body=payload,
            prefer="return=representation",
        )
        return rows[0]

    def delete_wish_item(self, item_id: int) -> None:
        self._rest("DELETE", "wish_items", params={"id": f"eq.{item_id}"})

    # --- Bookings ---
    def list_bookings(self, trip_id: int) -> list[dict[str, Any]]:
        rows = (
            self._rest("GET", "bookings", params={"trip_id": f"eq.{trip_id}"}) or []
        )
        return _sort_bookings(rows)

    def get_booking(self, booking_id: int) -> dict[str, Any] | None:
        rows = self._rest(
            "GET", "bookings", params={"id": f"eq.{booking_id}", "limit": "1"}
        )
        return rows[0] if rows else None

    def create_booking(self, trip_id: int, data: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "trip_id": trip_id,
            "type": data["type"],
            "title": data["title"],
            "cost": data["cost"],
            "booking_url": data["booking_url"],
            "memo": data["memo"],
            "date": data.get("date"),
            "day_number": data.get("day_number"),
        }
        rows = self._rest(
            "POST", "bookings", json_body=payload, prefer="return=representation"
        )
        return rows[0]

    def update_booking(self, booking_id: int, data: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "type": data["type"],
            "title": data["title"],
            "cost": data["cost"],
            "booking_url": data["booking_url"],
            "memo": data["memo"],
            "date": data.get("date"),
            "day_number": data.get("day_number"),
        }
        rows = self._rest(
            "PATCH",
            "bookings",
            params={"id": f"eq.{booking_id}"},
            json_body=payload,
            prefer="return=representation",
        )
        return rows[0]

    def delete_booking(self, booking_id: int) -> None:
        self._rest("DELETE", "bookings", params={"id": f"eq.{booking_id}"})

    # --- Photos & Supabase Storage ---
    def _upload_storage_object(
        self, rel_path: str, raw_bytes: bytes, content_type: str
    ) -> None:
        encoded_path = "/".join(quote(seg, safe="") for seg in rel_path.split("/"))
        url = f"{self.settings.url}/storage/v1/object/{self.settings.storage_bucket}/{encoded_path}"
        headers = self._headers(
            {
                "Content-Type": content_type or "application/octet-stream",
                "x-upsert": "true",
            }
        )
        try:
            resp = self._http_request(
                "POST", url, timeout=30.0, content=raw_bytes, headers=headers
            )
        except httpx.RequestError as exc:
            raise StorageRepositoryError(
                f"Supabase Storageへのアップロードに失敗しました: {exc}"
            ) from exc
        if resp.status_code >= 400:
            raise StorageRepositoryError(
                f"Supabase Storageエラー ({resp.status_code}): {resp.text}"
            )

    def _delete_storage_object(self, rel_path: str) -> None:
        encoded_path = "/".join(quote(seg, safe="") for seg in rel_path.split("/"))
        url = f"{self.settings.url}/storage/v1/object/{self.settings.storage_bucket}/{encoded_path}"
        try:
            self._http_request("DELETE", url, timeout=15.0, headers=self._headers())
        except httpx.RequestError:
            pass

    def list_photos(
        self, trip_id: int, day_number: int | None = None
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {"trip_id": f"eq.{trip_id}"}
        if day_number is not None:
            params["day_number"] = f"eq.{day_number}"
        rows = self._rest("GET", "photos", params=params) or []
        return _sort_photos(rows, filtered_day=day_number is not None)

    def get_photo(self, photo_id: int) -> dict[str, Any] | None:
        rows = self._rest(
            "GET", "photos", params={"id": f"eq.{photo_id}", "limit": "1"}
        )
        return rows[0] if rows else None

    def save_photo(
        self,
        trip_id: int,
        day_number: int | None,
        orig_name: str,
        ext: str,
        content_type: str,
        raw_bytes: bytes,
        exif: dict[str, Any],
        detected_code: str | None,
    ) -> dict[str, Any]:
        unique_name = f"{uuid.uuid4().hex}{ext}"
        rel_path = f"{trip_id}/{unique_name}"
        self._upload_storage_object(rel_path, raw_bytes, content_type)

        payload = {
            "trip_id": trip_id,
            "day_number": day_number,
            "file_path": rel_path,
            "original_filename": orig_name,
            "latitude": exif.get("latitude"),
            "longitude": exif.get("longitude"),
            "taken_at": exif.get("taken_at"),
            "detected_region_code": detected_code,
        }
        rows = self._rest(
            "POST", "photos", json_body=payload, prefer="return=representation"
        )
        return rows[0]

    def read_photo_bytes(self, rel_path: str) -> bytes | None:
        parts = [seg for seg in rel_path.split("/") if seg]
        if len(parts) != 2 or ".." in parts:
            return None
        encoded_path = "/".join(quote(seg, safe="") for seg in parts)
        auth_url = f"{self.settings.url}/storage/v1/object/{self.settings.storage_bucket}/{encoded_path}"
        pub_url = f"{self.settings.url}/storage/v1/object/public/{self.settings.storage_bucket}/{encoded_path}"
        try:
            resp = self._http_request("GET", auth_url, timeout=20.0, headers=self._headers())
            if resp.status_code == 200:
                return resp.content
            resp_pub = self._http_request("GET", pub_url, timeout=20.0)
            if resp_pub.status_code == 200:
                return resp_pub.content
        except httpx.RequestError:
            return None
        return None

    def delete_photo(self, photo_id: int) -> None:
        photo = self.get_photo(photo_id)
        if not photo:
            return
        trip = self.get_trip(int(photo["trip_id"]))
        if trip and trip.get("header_photo_id") == photo_id:
            self._rest(
                "PATCH",
                "trips",
                params={"id": f"eq.{trip['id']}"},
                json_body={"header_photo_id": None},
            )
        self._rest("DELETE", "photos", params={"id": f"eq.{photo_id}"})
        self._delete_storage_object(photo["file_path"])

    # --- Saved Collages ---
    def list_collages(self, trip_id: int) -> list[dict[str, Any]]:
        rows = (
            self._rest(
                "GET",
                "collages",
                params={"trip_id": f"eq.{trip_id}", "order": "id.desc"},
            )
            or []
        )
        return sorted(rows, key=lambda r: -int(r["id"]))

    def get_collage(self, collage_id: int) -> dict[str, Any] | None:
        rows = self._rest(
            "GET", "collages", params={"id": f"eq.{collage_id}", "limit": "1"}
        )
        return rows[0] if rows else None

    def save_collage(
        self,
        trip_id: int,
        title: str,
        subtitle: str,
        template: str,
        theme: str,
        raw_bytes: bytes,
    ) -> dict[str, Any]:
        unique_name = f"collage_{uuid.uuid4().hex}.png"
        rel_path = f"{trip_id}/{unique_name}"
        self._upload_storage_object(rel_path, raw_bytes, "image/png")

        payload = {
            "trip_id": trip_id,
            "title": title,
            "subtitle": subtitle,
            "template": template,
            "theme": theme,
            "file_path": rel_path,
        }
        rows = self._rest(
            "POST", "collages", json_body=payload, prefer="return=representation"
        )
        return rows[0]

    def delete_collage(self, collage_id: int) -> None:
        col = self.get_collage(collage_id)
        if not col:
            return
        self._rest("DELETE", "collages", params={"id": f"eq.{collage_id}"})
        self._delete_storage_object(col["file_path"])

    # --- Visited Regions ---
    def list_visited_regions(
        self,
        trip_id: int | None = None,
        allowed_trip_ids: list[int] | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {"order": "region_code.asc,id.desc"}
        if trip_id is not None:
            params["trip_id"] = f"eq.{trip_id}"
        elif allowed_trip_ids is not None:
            clean_ids = [int(i) for i in allowed_trip_ids]
            if not clean_ids:
                return []
            joined = ",".join(str(i) for i in clean_ids)
            params["trip_id"] = f"in.({joined})"
        return self._rest("GET", "visited_regions", params=params) or []

    def get_visited_region(self, region_id: int) -> dict[str, Any] | None:
        rows = self._rest(
            "GET", "visited_regions", params={"id": f"eq.{region_id}", "limit": "1"}
        )
        return rows[0] if rows else None

    def add_visited_region(
        self,
        code: str,
        name: str,
        trip_id: int | None,
        source: str = "manual",
        user_id: str = "local",
    ) -> dict[str, Any]:
        check_params: dict[str, str] = {
            "user_id": f"eq.{user_id}",
            "region_code": f"eq.{code}",
            "limit": "1",
        }
        if trip_id is None:
            check_params["trip_id"] = "is.null"
        else:
            check_params["trip_id"] = f"eq.{trip_id}"

        existing = self._rest("GET", "visited_regions", params=check_params)
        if existing:
            return existing[0]

        payload = {
            "user_id": user_id,
            "region_code": code,
            "region_name": name,
            "trip_id": trip_id,
            "source": source,
        }
        rows = self._rest(
            "POST",
            "visited_regions",
            json_body=payload,
            prefer="return=representation",
        )
        return rows[0]

    def delete_visited_region(self, region_id: int) -> None:
        self._rest("DELETE", "visited_regions", params={"id": f"eq.{region_id}"})

    # --- Collaboration: Members & Comments ---
    def list_members(self, trip_id: int) -> list[dict[str, Any]]:
        rows = (
            self._rest(
                "GET",
                "trip_members",
                params={"trip_id": f"eq.{trip_id}", "order": "id.asc"},
            )
            or []
        )
        return sorted(rows, key=lambda r: int(r["id"]))

    def get_member(self, trip_id: int, member_id: int) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "trip_members",
            params={
                "id": f"eq.{member_id}",
                "trip_id": f"eq.{trip_id}",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def get_member_by_name(self, trip_id: int, name: str) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "trip_members",
            params={
                "trip_id": f"eq.{trip_id}",
                "name": f"eq.{name}",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def add_member(
        self,
        trip_id: int,
        name: str,
        role: str = "メンバー",
        *,
        ignore_existing: bool = False,
    ) -> dict[str, Any]:
        existing = self.get_member_by_name(trip_id, name)
        if existing:
            if ignore_existing:
                return existing
            raise ValueError("duplicate_member")
        rows = self._rest(
            "POST",
            "trip_members",
            json_body={"trip_id": trip_id, "name": name, "role": role},
            prefer="return=representation",
        )
        return rows[0]

    def update_member(self, member_id: int, name: str, role: str) -> dict[str, Any]:
        rows = self._rest(
            "PATCH",
            "trip_members",
            params={"id": f"eq.{member_id}"},
            json_body={"name": name, "role": role},
            prefer="return=representation",
        )
        return rows[0]

    def update_member_plan(
        self, member_id: int, data: dict[str, Any]
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        for col in (
            "origin",
            "budget",
            "estimated_flight_price",
            "flight_search_results",
            "flight_searched_at",
        ):
            if col in data:
                payload[col] = data[col]
        if not payload:
            rows = self._rest(
                "GET",
                "trip_members",
                params={"id": f"eq.{member_id}", "limit": "1"},
            )
            return rows[0]
        rows = self._rest(
            "PATCH",
            "trip_members",
            params={"id": f"eq.{member_id}"},
            json_body=payload,
            prefer="return=representation",
        )
        return rows[0]

    def delete_member(self, member_id: int) -> None:
        self._rest("DELETE", "trip_members", params={"id": f"eq.{member_id}"})

    def list_comments(self, trip_id: int) -> list[dict[str, Any]]:
        rows = (
            self._rest(
                "GET",
                "trip_comments",
                params={"trip_id": f"eq.{trip_id}", "order": "id.asc"},
            )
            or []
        )
        return sorted(rows, key=lambda r: int(r["id"]))

    def get_comment(self, trip_id: int, comment_id: int) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "trip_comments",
            params={
                "id": f"eq.{comment_id}",
                "trip_id": f"eq.{trip_id}",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def add_comment(
        self, trip_id: int, author_name: str, body: str
    ) -> dict[str, Any]:
        rows = self._rest(
            "POST",
            "trip_comments",
            json_body={
                "trip_id": trip_id,
                "author_name": author_name,
                "body": body,
            },
            prefer="return=representation",
        )
        return rows[0]

    def delete_comment(self, comment_id: int) -> None:
        self._rest("DELETE", "trip_comments", params={"id": f"eq.{comment_id}"})


def get_repository() -> SqliteRepository | SupabaseRepository:
    """Return SupabaseRepository when SUPABASE_URL & SUPABASE_KEY are set, else SqliteRepository."""
    settings = get_supabase_settings()
    if settings.enabled:
        return SupabaseRepository(settings)
    return SqliteRepository()
