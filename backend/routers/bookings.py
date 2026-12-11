"""Bookings CRUD and automatic confirmation email / URL parser."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from backend.db import db_session
from backend.schemas import (
    BookingCreate,
    BookingParseRequest,
    BookingParseResponse,
    BookingResponse,
    BookingUpdate,
)
from backend.services.booking_parser import parse_booking_text

router = APIRouter(tags=["bookings"])


@router.post("/api/bookings/parse", response_model=BookingParseResponse)
def parse_booking(payload: BookingParseRequest):
    return parse_booking_text(payload.text)


@router.get("/api/trips/{trip_id}/bookings", response_model=list[BookingResponse])
def list_bookings(trip_id: int):
    with db_session() as conn:
        trip = conn.execute("SELECT id FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found")
        rows = conn.execute(
            """
            SELECT * FROM bookings
            WHERE trip_id = ?
            ORDER BY COALESCE(day_number, 9999) ASC, COALESCE(date, '9999-12-31') ASC, id DESC
            """,
            (trip_id,),
        ).fetchall()
        return [dict(r) for r in rows]


@router.post(
    "/api/trips/{trip_id}/bookings",
    response_model=BookingResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_booking(trip_id: int, payload: BookingCreate):
    with db_session() as conn:
        trip = conn.execute("SELECT id FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found")

        cur = conn.execute(
            """
            INSERT INTO bookings (
                trip_id, type, title, cost, booking_url, memo, date, day_number
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trip_id,
                payload.type,
                payload.title.strip(),
                payload.cost,
                payload.booking_url.strip(),
                payload.memo.strip(),
                payload.date.isoformat() if payload.date else None,
                payload.day_number,
            ),
        )
        row = conn.execute("SELECT * FROM bookings WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


@router.patch("/api/bookings/{booking_id}", response_model=BookingResponse)
def update_booking(booking_id: int, payload: BookingUpdate):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Booking not found")
        existing = dict(row)

        if payload.clear_date:
            b_date = None
        elif payload.date is not None:
            b_date = payload.date.isoformat()
        else:
            b_date = existing["date"]

        if payload.clear_day_number:
            day_num = None
        elif payload.day_number is not None:
            day_num = payload.day_number
        else:
            day_num = existing["day_number"]

        conn.execute(
            """
            UPDATE bookings
            SET type = ?, title = ?, cost = ?, booking_url = ?, memo = ?, date = ?, day_number = ?
            WHERE id = ?
            """,
            (
                payload.type if payload.type is not None else existing["type"],
                payload.title.strip() if payload.title is not None else existing["title"],
                payload.cost if payload.cost is not None else existing["cost"],
                payload.booking_url.strip()
                if payload.booking_url is not None
                else existing["booking_url"],
                payload.memo.strip() if payload.memo is not None else existing["memo"],
                b_date,
                day_num,
                booking_id,
            ),
        )
        updated = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        return dict(updated)


@router.delete("/api/bookings/{booking_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_booking(booking_id: int):
    with db_session() as conn:
        row = conn.execute("SELECT id FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Booking not found")
        conn.execute("DELETE FROM bookings WHERE id = ?", (booking_id,))
