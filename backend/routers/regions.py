"""Japan 47-prefecture master list and visited-regions endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query, status

from backend.db import db_session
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
def list_visited_regions(trip_id: Optional[int] = Query(default=None)):
    with db_session() as conn:
        if trip_id is not None:
            rows = conn.execute(
                "SELECT * FROM visited_regions WHERE trip_id = ? ORDER BY region_code ASC, id DESC",
                (trip_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM visited_regions ORDER BY region_code ASC, id DESC"
            ).fetchall()
        return [dict(r) for r in rows]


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

    with db_session() as conn:
        if payload.trip_id is not None:
            trip = conn.execute("SELECT id FROM trips WHERE id = ?", (payload.trip_id,)).fetchone()
            if not trip:
                raise HTTPException(status_code=404, detail="Trip not found")

        conn.execute(
            """
            INSERT OR IGNORE INTO visited_regions (user_id, region_code, region_name, trip_id, source)
            VALUES ('local', ?, ?, ?, 'manual')
            """,
            (code, pref["name"], payload.trip_id),
        )
        if payload.trip_id is None:
            row = conn.execute(
                """
                SELECT * FROM visited_regions
                WHERE user_id = 'local' AND region_code = ? AND trip_id IS NULL
                ORDER BY id DESC LIMIT 1
                """,
                (code,),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT * FROM visited_regions
                WHERE user_id = 'local' AND region_code = ? AND trip_id = ?
                ORDER BY id DESC LIMIT 1
                """,
                (code, payload.trip_id),
            ).fetchone()
        return dict(row)


@router.delete("/api/visited-regions/{region_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_visited_region(region_id: int):
    with db_session() as conn:
        row = conn.execute("SELECT id FROM visited_regions WHERE id = ?", (region_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Visited region not found")
        conn.execute("DELETE FROM visited_regions WHERE id = ?", (region_id,))
