"""Wish item CRUD and Google Maps / SNS URL share text parser."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from backend.db import db_session
from backend.schemas import (
    WishItemCreate,
    WishItemResponse,
    WishItemUpdate,
    WishUrlParseRequest,
    WishUrlParseResponse,
)
from backend.services.booking_parser import parse_wish_share_text

router = APIRouter(tags=["wish_items"])


@router.post("/api/wish-items/parse-url", response_model=WishUrlParseResponse)
def parse_wish_url(payload: WishUrlParseRequest):
    return parse_wish_share_text(payload.text)


@router.get("/api/trips/{trip_id}/wish-items", response_model=list[WishItemResponse])
def list_wish_items(trip_id: int):
    with db_session() as conn:
        trip = conn.execute("SELECT id FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found")
        rows = conn.execute(
            """
            SELECT * FROM wish_items
            WHERE trip_id = ?
            ORDER BY COALESCE(assigned_day, 9999) ASC, area ASC, id DESC
            """,
            (trip_id,),
        ).fetchall()
        return [dict(r) for r in rows]


@router.post(
    "/api/trips/{trip_id}/wish-items",
    response_model=WishItemResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_wish_item(trip_id: int, payload: WishItemCreate):
    with db_session() as conn:
        trip = conn.execute("SELECT id FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found")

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
                payload.category,
                payload.name.strip(),
                payload.area.strip(),
                payload.budget_tier,
                payload.url.strip(),
                payload.estimated_cost,
                payload.assigned_day,
                payload.memo.strip(),
            ),
        )
        row = conn.execute("SELECT * FROM wish_items WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


@router.patch("/api/wish-items/{item_id}", response_model=WishItemResponse)
def update_wish_item(item_id: int, payload: WishItemUpdate):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM wish_items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Wish item not found")
        existing = dict(row)

        if payload.clear_assigned_day:
            assigned_day = None
        elif payload.assigned_day is not None:
            assigned_day = payload.assigned_day
        else:
            assigned_day = existing["assigned_day"]

        conn.execute(
            """
            UPDATE wish_items
            SET category = ?, name = ?, area = ?, budget_tier = ?, url = ?,
                estimated_cost = ?, assigned_day = ?, memo = ?
            WHERE id = ?
            """,
            (
                payload.category if payload.category is not None else existing["category"],
                payload.name.strip() if payload.name is not None else existing["name"],
                payload.area.strip() if payload.area is not None else existing["area"],
                payload.budget_tier if payload.budget_tier is not None else existing["budget_tier"],
                payload.url.strip() if payload.url is not None else existing["url"],
                payload.estimated_cost if payload.estimated_cost is not None else existing["estimated_cost"],
                assigned_day,
                payload.memo.strip() if payload.memo is not None else existing["memo"],
                item_id,
            ),
        )
        updated = conn.execute("SELECT * FROM wish_items WHERE id = ?", (item_id,)).fetchone()
        return dict(updated)


@router.delete("/api/wish-items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_wish_item(item_id: int):
    with db_session() as conn:
        row = conn.execute("SELECT id FROM wish_items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Wish item not found")
        conn.execute("DELETE FROM wish_items WHERE id = ?", (item_id,))
