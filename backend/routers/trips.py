"""Trip CRUD, flexible date pattern exploration, candidate pricing, and budget summary."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from fastapi import APIRouter, HTTPException, status

from backend.db import db_session, generate_share_code
from backend.schemas import (
    BudgetSummaryResponse,
    DateCandidateResponse,
    DateCandidateUpsert,
    DatePatternResponse,
    DaySummary,
    TripCreate,
    TripRecommendationResponse,
    TripResponse,
    TripUpdate,
)
from backend.services.date_search import generate_date_patterns, merge_and_rank_patterns
from backend.services.recommendations import build_trip_recommendations

router = APIRouter(prefix="/api/trips", tags=["trips"])


def _row_to_trip(row, conn=None) -> dict:
    d = dict(row)
    if d.get("share_code") is None:
        d["share_code"] = ""
    header_id = d.get("header_photo_id")
    d["header_image_url"] = None
    if header_id is not None and conn is not None:
        ph = conn.execute(
            "SELECT file_path FROM photos WHERE id = ? AND trip_id = ?",
            (header_id, d["id"]),
        ).fetchone()
        if ph:
            d["header_image_url"] = f"/api/uploads/{d['id']}/{Path(ph['file_path']).name}"
        else:
            d["header_photo_id"] = None
    return d


def _get_trip_or_404(conn, trip_id: int) -> dict:
    row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Trip not found")
    return _row_to_trip(row, conn)


@router.get("", response_model=list[TripResponse])
def list_trips():
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM trips ORDER BY created_at DESC, id DESC").fetchall()
        return [_row_to_trip(r, conn) for r in rows]


@router.post("", response_model=TripResponse, status_code=status.HTTP_201_CREATED)
def create_trip(payload: TripCreate):
    with db_session() as conn:
        while True:
            share_code = generate_share_code()
            if not conn.execute(
                "SELECT 1 FROM trips WHERE share_code = ?", (share_code,)
            ).fetchone():
                break

        cur = conn.execute(
            """
            INSERT INTO trips (
                title, origin, destination, start_window, end_window,
                nights, must_include_date, confirmed_start_date, budget, status, share_code
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.title.strip(),
                payload.origin.strip(),
                payload.destination.strip(),
                payload.start_window.isoformat(),
                payload.end_window.isoformat(),
                payload.nights,
                payload.must_include_date.isoformat() if payload.must_include_date else None,
                payload.confirmed_start_date.isoformat() if payload.confirmed_start_date else None,
                payload.budget,
                payload.status,
                share_code,
            ),
        )
        trip_id = cur.lastrowid
        conn.execute(
            "INSERT OR IGNORE INTO trip_members (trip_id, name, role) VALUES (?, '自分', '幹事')",
            (trip_id,),
        )
        row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        return _row_to_trip(row, conn)


@router.get("/{trip_id}", response_model=TripResponse)
def get_trip(trip_id: int):
    with db_session() as conn:
        return _get_trip_or_404(conn, trip_id)


@router.patch("/{trip_id}", response_model=TripResponse)
def update_trip(trip_id: int, payload: TripUpdate):
    with db_session() as conn:
        existing = _get_trip_or_404(conn, trip_id)

        start_w = (
            payload.start_window.isoformat()
            if payload.start_window is not None
            else existing["start_window"]
        )
        end_w = (
            payload.end_window.isoformat()
            if payload.end_window is not None
            else existing["end_window"]
        )
        if date.fromisoformat(end_w) < date.fromisoformat(start_w):
            raise HTTPException(
                status_code=422, detail="end_window must be on or after start_window"
            )

        if payload.clear_must_include_date:
            must_date = None
        elif payload.must_include_date is not None:
            must_date = payload.must_include_date.isoformat()
        else:
            must_date = existing["must_include_date"]

        if must_date is not None:
            if not (date.fromisoformat(start_w) <= date.fromisoformat(must_date) <= date.fromisoformat(end_w)):
                raise HTTPException(
                    status_code=422,
                    detail="must_include_date must fall within start_window and end_window",
                )

        if payload.clear_confirmed_start_date:
            confirmed_start = None
        elif payload.confirmed_start_date is not None:
            confirmed_start = payload.confirmed_start_date.isoformat()
        else:
            confirmed_start = existing["confirmed_start_date"]

        if payload.clear_header_photo:
            header_photo_id = None
        elif payload.header_photo_id is not None:
            ph = conn.execute(
                "SELECT id FROM photos WHERE id = ? AND trip_id = ?",
                (payload.header_photo_id, trip_id),
            ).fetchone()
            if not ph:
                raise HTTPException(
                    status_code=404, detail="指定された写真がこの旅行に見つかりません。"
                )
            header_photo_id = payload.header_photo_id
        else:
            header_photo_id = existing.get("header_photo_id")

        conn.execute(
            """
            UPDATE trips
            SET title = ?, origin = ?, destination = ?, start_window = ?, end_window = ?,
                nights = ?, must_include_date = ?, confirmed_start_date = ?, budget = ?, status = ?,
                header_photo_id = ?
            WHERE id = ?
            """,
            (
                payload.title.strip() if payload.title is not None else existing["title"],
                payload.origin.strip() if payload.origin is not None else existing["origin"],
                payload.destination.strip() if payload.destination is not None else existing["destination"],
                start_w,
                end_w,
                payload.nights if payload.nights is not None else existing["nights"],
                must_date,
                confirmed_start,
                payload.budget if payload.budget is not None else existing["budget"],
                payload.status if payload.status is not None else existing.get("status", "計画中"),
                header_photo_id,
                trip_id,
            ),
        )
        row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        return _row_to_trip(row, conn)


@router.delete("/{trip_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_trip(trip_id: int):
    with db_session() as conn:
        _get_trip_or_404(conn, trip_id)
        conn.execute("DELETE FROM trips WHERE id = ?", (trip_id,))


@router.get("/{trip_id}/date-patterns", response_model=list[DatePatternResponse])
def get_date_patterns(trip_id: int):
    with db_session() as conn:
        trip = _get_trip_or_404(conn, trip_id)
        patterns = generate_date_patterns(
            start_window=date.fromisoformat(trip["start_window"]),
            end_window=date.fromisoformat(trip["end_window"]),
            nights=trip["nights"],
            must_include_date=(
                date.fromisoformat(trip["must_include_date"])
                if trip["must_include_date"]
                else None
            ),
        )
        rows = conn.execute(
            "SELECT * FROM date_candidates WHERE trip_id = ?", (trip_id,)
        ).fetchall()
        candidates_by_pair = {
            (r["start_date"], r["end_date"]): dict(r) for r in rows
        }
        return merge_and_rank_patterns(
            patterns=patterns,
            candidates_by_pair=candidates_by_pair,
            origin=trip["origin"],
            destination=trip["destination"],
            confirmed_start_date=trip["confirmed_start_date"],
        )


@router.put("/{trip_id}/date-candidates", response_model=DateCandidateResponse)
def upsert_date_candidate(trip_id: int, payload: DateCandidateUpsert):
    if payload.end_date <= payload.start_date:
        raise HTTPException(status_code=422, detail="end_date must be after start_date")

    with db_session() as conn:
        _get_trip_or_404(conn, trip_id)
        s_iso = payload.start_date.isoformat()
        e_iso = payload.end_date.isoformat()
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
                s_iso,
                e_iso,
                payload.transport_cost,
                payload.lodging_cost,
                payload.memo.strip(),
            ),
        )
        row = conn.execute(
            """
            SELECT * FROM date_candidates
            WHERE trip_id = ? AND start_date = ? AND end_date = ?
            """,
            (trip_id, s_iso, e_iso),
        ).fetchone()
        return dict(row)


@router.get("/{trip_id}/summary", response_model=BudgetSummaryResponse)
def get_trip_summary(trip_id: int):
    with db_session() as conn:
        trip = _get_trip_or_404(conn, trip_id)
        total_days = trip["nights"] + 1
        confirmed_start = (
            date.fromisoformat(trip["confirmed_start_date"])
            if trip["confirmed_start_date"]
            else None
        )

        bookings = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM bookings WHERE trip_id = ?", (trip_id,)
            ).fetchall()
        ]
        wish_items = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM wish_items WHERE trip_id = ?", (trip_id,)
            ).fetchall()
        ]

        bookings_total = sum(b["cost"] for b in bookings)
        planned_wish_total = sum(
            w["estimated_cost"] for w in wish_items if w["assigned_day"] is not None
        )
        unassigned_wish_total = sum(
            w["estimated_cost"] for w in wish_items if w["assigned_day"] is None
        )
        total_estimated = bookings_total + planned_wish_total
        remaining = trip["budget"] - total_estimated

        days: list[DaySummary] = []
        for day_num in range(1, total_days + 1):
            day_date = (
                (confirmed_start + timedelta(days=day_num - 1)).isoformat()
                if confirmed_start
                else None
            )

            day_bookings_cost = 0
            for b in bookings:
                if b["day_number"] == day_num or (
                    b["day_number"] is None and day_date is not None and b["date"] == day_date
                ):
                    day_bookings_cost += b["cost"]

            day_wishes = [w for w in wish_items if w["assigned_day"] == day_num]
            day_wish_cost = sum(w["estimated_cost"] for w in day_wishes)
            areas = sorted({w["area"].strip() for w in day_wishes if w["area"].strip()})

            days.append(
                DaySummary(
                    day_number=day_num,
                    date=day_date,
                    bookings_cost=day_bookings_cost,
                    wish_cost=day_wish_cost,
                    subtotal=day_bookings_cost + day_wish_cost,
                    areas=areas,
                    area_warning=len(areas) >= 3,
                )
            )

        return BudgetSummaryResponse(
            trip_id=trip_id,
            budget=trip["budget"],
            bookings_total=bookings_total,
            planned_wish_total=planned_wish_total,
            unassigned_wish_total=unassigned_wish_total,
            total_estimated=total_estimated,
            remaining=remaining,
            days=days,
        )


@router.get("/{trip_id}/recommendations", response_model=TripRecommendationResponse)
def get_trip_recommendations(trip_id: int):
    with db_session() as conn:
        trip = _get_trip_or_404(conn, trip_id)
        date_candidates = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM date_candidates WHERE trip_id = ?", (trip_id,)
            ).fetchall()
        ]
        wish_items = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM wish_items WHERE trip_id = ?", (trip_id,)
            ).fetchall()
        ]
        bookings = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM bookings WHERE trip_id = ?", (trip_id,)
            ).fetchall()
        ]
        return build_trip_recommendations(
            trip=trip,
            date_candidates=date_candidates,
            wish_items=wish_items,
            bookings=bookings,
        )
