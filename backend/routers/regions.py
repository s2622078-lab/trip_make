"""Japan 47-prefecture master list and visited-regions endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query, status

from backend.repository import get_repository
from backend.schemas import (
    PrefectureResponse,
    VisitedRegionCreate,
    VisitedRegionResponse,
)
from backend.services.exif_geo import JAPAN_PREFECTURES, PREFECTURE_BY_CODE

router = APIRouter(tags=["regions"])


@router.get("/api/prefectures", response_model=list[PrefectureResponse])
def list_prefectures():
    return [
        PrefectureResponse(
            code=p["code"],
            name=p["name"],
            region_group=p["region_group"],
            lat=p["lat"],
            lon=p["lon"],
        )
        for p in JAPAN_PREFECTURES
    ]


@router.get("/api/visited-regions", response_model=list[VisitedRegionResponse])
def list_visited_regions(
    trip_id: Optional[int] = Query(default=None),
    trip_ids: Optional[str] = Query(default=None),
):
    repo = get_repository()
    if trip_id is not None:
        return repo.list_visited_regions(trip_id=trip_id)
    if trip_ids is not None:
        parsed_ids = [
            int(s.strip()) for s in trip_ids.split(",") if s.strip().isdigit()
        ]
        return repo.list_visited_regions(allowed_trip_ids=parsed_ids)
    return repo.list_visited_regions()


@router.post(
    "/api/visited-regions",
    response_model=VisitedRegionResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_visited_region(payload: VisitedRegionCreate):
    code = payload.region_code.strip().upper()
    pref = PREFECTURE_BY_CODE.get(code)
    if not pref:
        raise HTTPException(status_code=404, detail="Unknown prefecture code")

    repo = get_repository()
    if payload.trip_id is not None and not repo.get_trip(payload.trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")

    return repo.add_visited_region(
        code=code,
        name=pref["name"],
        trip_id=payload.trip_id,
        source="manual",
        user_id="local",
    )


@router.delete("/api/visited-regions/{region_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_visited_region(region_id: int):
    repo = get_repository()
    if not repo.get_visited_region(region_id):
        raise HTTPException(status_code=404, detail="Visited region not found")
    repo.delete_visited_region(region_id)
