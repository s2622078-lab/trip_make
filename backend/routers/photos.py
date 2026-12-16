"""Photo uploads, EXIF region auto-painting, and SNS collage generation."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile, status

from backend.db import db_session, get_uploads_dir
from backend.schemas import CollageRequest, PhotoResponse, VisitedRegionInfo
from backend.services.collage import generate_collage
from backend.services.exif_geo import (
    PREFECTURE_BY_CODE,
    detect_prefecture,
    extract_exif_metadata,
)

router = APIRouter(tags=["photos"])

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def _photo_row_to_response(
    row: dict, auto_marked: VisitedRegionInfo | None = None
) -> PhotoResponse:
    code = row["detected_region_code"]
    pref_name = PREFECTURE_BY_CODE[code]["name"] if code and code in PREFECTURE_BY_CODE else None
    filename = Path(row["file_path"]).name
    return PhotoResponse(
        id=row["id"],
        trip_id=row["trip_id"],
        day_number=row["day_number"],
        file_path=row["file_path"],
        image_url=f"/api/uploads/{row['trip_id']}/{filename}",
        original_filename=row["original_filename"],
        latitude=row["latitude"],
        longitude=row["longitude"],
        taken_at=row["taken_at"],
        detected_region_code=code,
        detected_region_name=pref_name,
        created_at=row["created_at"],
        auto_marked_region=auto_marked,
    )


@router.get("/api/trips/{trip_id}/photos", response_model=list[PhotoResponse])
def list_photos(trip_id: int, day_number: Optional[int] = Query(default=None, ge=1)):
    with db_session() as conn:
        trip = conn.execute("SELECT id FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found")

        if day_number is not None:
            rows = conn.execute(
                "SELECT * FROM photos WHERE trip_id = ? AND day_number = ? ORDER BY id DESC",
                (trip_id, day_number),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM photos WHERE trip_id = ? ORDER BY COALESCE(day_number, 9999) ASC, id DESC",
                (trip_id,),
            ).fetchall()

        return [_photo_row_to_response(dict(r)) for r in rows]


@router.post(
    "/api/trips/{trip_id}/photos",
    response_model=PhotoResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_photo(
    trip_id: int,
    file: UploadFile = File(...),
    day_number: Optional[int] = Form(default=None),
):
    if day_number is not None and day_number < 1:
        raise HTTPException(status_code=422, detail="day_number must be >= 1")

    orig_name = file.filename or "photo.jpg"
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Unsupported image format. Please upload JPG, PNG, or WEBP.",
        )

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")

    exif = extract_exif_metadata(raw_bytes)
    detected = detect_prefecture(exif["latitude"], exif["longitude"])
    detected_code = detected[0] if detected else None

    with db_session() as conn:
        trip = conn.execute("SELECT id FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found")

        trip_dir = get_uploads_dir() / str(trip_id)
        trip_dir.mkdir(parents=True, exist_ok=True)
        unique_name = f"{uuid.uuid4().hex}{ext}"
        dest_path = trip_dir / unique_name
        dest_path.write_bytes(raw_bytes)

        rel_path = f"{trip_id}/{unique_name}"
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
                exif["latitude"],
                exif["longitude"],
                exif["taken_at"],
                detected_code,
            ),
        )

        auto_marked: VisitedRegionInfo | None = None
        if detected is not None:
            reg_code, reg_name = detected
            conn.execute(
                """
                INSERT OR IGNORE INTO visited_regions (user_id, region_code, region_name, trip_id, source)
                VALUES ('local', ?, ?, ?, 'exif')
                """,
                (reg_code, reg_name, trip_id),
            )
            auto_marked = VisitedRegionInfo(
                region_code=reg_code,
                region_name=reg_name,
                source="exif",
            )

        row = conn.execute("SELECT * FROM photos WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _photo_row_to_response(dict(row), auto_marked=auto_marked)


@router.delete("/api/photos/{photo_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_photo(photo_id: int):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Photo not found")
        file_path = get_uploads_dir() / row["file_path"]
        conn.execute("UPDATE trips SET header_photo_id = NULL WHERE header_photo_id = ?", (photo_id,))
        conn.execute("DELETE FROM photos WHERE id = ?", (photo_id,))

    if file_path.exists() and file_path.is_file():
        file_path.unlink()


@router.post("/api/trips/{trip_id}/collage")
def create_collage(trip_id: int, payload: CollageRequest):
    with db_session() as conn:
        trip = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found")

        if payload.photo_ids:
            placeholders = ",".join("?" for _ in payload.photo_ids)
            rows = conn.execute(
                f"SELECT * FROM photos WHERE trip_id = ? AND id IN ({placeholders}) ORDER BY id ASC",
                (trip_id, *payload.photo_ids),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM photos WHERE trip_id = ? ORDER BY COALESCE(day_number, 9999) ASC, id ASC",
                (trip_id,),
            ).fetchall()

        if not rows:
            raise HTTPException(status_code=400, detail="コラージュを作成する写真がありません。")

        uploads_dir = get_uploads_dir()
        paths = [uploads_dir / r["file_path"] for r in rows]

        title = payload.title.strip() or trip["title"]
        subtitle = payload.subtitle.strip()
        if not subtitle and trip["destination"]:
            subtitle = trip["destination"]

    try:
        png_bytes = generate_collage(
            image_paths=paths,
            template=payload.template,
            title=title,
            subtitle=subtitle,
            theme=payload.theme,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return Response(content=png_bytes, media_type="image/png")
