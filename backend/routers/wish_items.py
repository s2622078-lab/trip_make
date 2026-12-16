"""Wish item CRUD and Google Maps / SNS URL share text parser."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from backend.repository import get_repository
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
    repo = get_repository()
    if not repo.get_trip(trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    return repo.list_wish_items(trip_id)


@router.post(
    "/api/trips/{trip_id}/wish-items",
    response_model=WishItemResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_wish_item(trip_id: int, payload: WishItemCreate):
    repo = get_repository()
    if not repo.get_trip(trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    return repo.create_wish_item(
        trip_id,
        {
            "category": payload.category,
            "name": payload.name.strip(),
            "area": payload.area.strip(),
            "budget_tier": payload.budget_tier,
            "url": payload.url.strip(),
            "estimated_cost": payload.estimated_cost,
            "assigned_day": payload.assigned_day,
            "memo": payload.memo.strip(),
        },
    )


@router.patch("/api/wish-items/{item_id}", response_model=WishItemResponse)
def update_wish_item(item_id: int, payload: WishItemUpdate):
    repo = get_repository()
    existing = repo.get_wish_item(item_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Wish item not found")

    if payload.clear_assigned_day:
        assigned_day = None
    elif payload.assigned_day is not None:
        assigned_day = payload.assigned_day
    else:
        assigned_day = existing["assigned_day"]

    return repo.update_wish_item(
        item_id,
        {
            "category": (
                payload.category if payload.category is not None else existing["category"]
            ),
            "name": (
                payload.name.strip() if payload.name is not None else existing["name"]
            ),
            "area": (
                payload.area.strip() if payload.area is not None else existing["area"]
            ),
            "budget_tier": (
                payload.budget_tier
                if payload.budget_tier is not None
                else existing["budget_tier"]
            ),
            "url": payload.url.strip() if payload.url is not None else existing["url"],
            "estimated_cost": (
                payload.estimated_cost
                if payload.estimated_cost is not None
                else existing["estimated_cost"]
            ),
            "assigned_day": assigned_day,
            "memo": (
                payload.memo.strip() if payload.memo is not None else existing["memo"]
            ),
        },
    )


@router.delete("/api/wish-items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_wish_item(item_id: int):
    repo = get_repository()
    if not repo.get_wish_item(item_id):
        raise HTTPException(status_code=404, detail="Wish item not found")
    repo.delete_wish_item(item_id)
