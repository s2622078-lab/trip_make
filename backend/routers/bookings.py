"""Bookings CRUD and automatic confirmation email / URL parser."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from backend.repository import get_repository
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
    repo = get_repository()
    if not repo.get_trip(trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    return repo.list_bookings(trip_id)


@router.post(
    "/api/trips/{trip_id}/bookings",
    response_model=BookingResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_booking(trip_id: int, payload: BookingCreate):
    repo = get_repository()
    if not repo.get_trip(trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    return repo.create_booking(
        trip_id,
        {
            "type": payload.type,
            "title": payload.title.strip(),
            "cost": payload.cost,
            "booking_url": payload.booking_url.strip(),
            "memo": payload.memo.strip(),
            "date": payload.date.isoformat() if payload.date else None,
            "day_number": payload.day_number,
        },
    )


@router.patch("/api/bookings/{booking_id}", response_model=BookingResponse)
def update_booking(booking_id: int, payload: BookingUpdate):
    repo = get_repository()
    existing = repo.get_booking(booking_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Booking not found")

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

    return repo.update_booking(
        booking_id,
        {
            "type": payload.type if payload.type is not None else existing["type"],
            "title": (
                payload.title.strip() if payload.title is not None else existing["title"]
            ),
            "cost": payload.cost if payload.cost is not None else existing["cost"],
            "booking_url": (
                payload.booking_url.strip()
                if payload.booking_url is not None
                else existing["booking_url"]
            ),
            "memo": (
                payload.memo.strip() if payload.memo is not None else existing["memo"]
            ),
            "date": b_date,
            "day_number": day_num,
        },
    )


@router.delete("/api/bookings/{booking_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_booking(booking_id: int):
    repo = get_repository()
    if not repo.get_booking(booking_id):
        raise HTTPException(status_code=404, detail="Booking not found")
    repo.delete_booking(booking_id)
