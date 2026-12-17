"""Photo uploads, EXIF region auto-painting, and SNS collage generation."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile, status

from backend.repository import get_repository
from backend.schemas import CollageRequest, CollageResponse, PhotoResponse, VisitedRegionInfo
from backend.services.collage import generate_collage
from backend.services.exif_geo import (
    PREFECTURE_BY_CODE,
    convert_heic_to_jpeg,
    detect_prefecture,
    extract_exif_metadata,
)

router = APIRouter(tags=["photos"])

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
HEIF_EXTENSIONS = {".heic", ".heif"}


def _photo_row_to_response(
    row: dict, auto_marked: VisitedRegionInfo | None = None
) -> PhotoResponse:
    code = row["detected_region_code"]
    pref_name = (
        PREFECTURE_BY_CODE[code]["name"] if code and code in PREFECTURE_BY_CODE else None
    )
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
    repo = get_repository()
    if not repo.get_trip(trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    rows = repo.list_photos(trip_id, day_number=day_number)
    return [_photo_row_to_response(r) for r in rows]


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
            detail="Unsupported image format. Please upload JPG, PNG, WEBP, or HEIC.",
        )

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")

    repo = get_repository()
    if not repo.get_trip(trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")

    exif = extract_exif_metadata(raw_bytes)
    content_type = file.content_type or "image/jpeg"

    if ext in HEIF_EXTENSIONS:
        try:
            raw_bytes, ext, content_type, orig_name = convert_heic_to_jpeg(
                raw_bytes, orig_name
            )
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"HEIC画像のJPEG変換に失敗しました: {exc}",
            ) from exc

    detected = detect_prefecture(exif["latitude"], exif["longitude"])
    detected_code = detected[0] if detected else None

    saved = repo.save_photo(
        trip_id=trip_id,
        day_number=day_number,
        orig_name=orig_name,
        ext=ext,
        content_type=content_type,
        raw_bytes=raw_bytes,
        exif=exif,
        detected_code=detected_code,
    )

    auto_marked: VisitedRegionInfo | None = None
    if detected is not None:
        reg_code, reg_name = detected
        repo.add_visited_region(
            code=reg_code,
            name=reg_name,
            trip_id=trip_id,
            source="exif",
            user_id="local",
        )
        auto_marked = VisitedRegionInfo(
            region_code=reg_code,
            region_name=reg_name,
            source="exif",
        )

    return _photo_row_to_response(saved, auto_marked=auto_marked)


@router.delete("/api/photos/{photo_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_photo(photo_id: int):
    repo = get_repository()
    if not repo.get_photo(photo_id):
        raise HTTPException(status_code=404, detail="Photo not found")
    repo.delete_photo(photo_id)


def _collage_row_to_response(row: dict) -> CollageResponse:
    filename = Path(row["file_path"]).name
    return CollageResponse(
        id=row["id"],
        trip_id=row["trip_id"],
        title=row.get("title") or "",
        subtitle=row.get("subtitle") or "",
        template=row.get("template") or "grid",
        theme=row.get("theme") or "cream",
        file_path=row["file_path"],
        image_url=f"/api/uploads/{row['trip_id']}/{filename}",
        created_at=row["created_at"],
    )


def _render_collage_png(repo, trip: dict, payload: CollageRequest) -> tuple[bytes, str, str]:
    trip_id = int(trip["id"])
    all_photos = repo.list_photos(trip_id)
    if payload.photo_ids:
        by_id = {int(p["id"]): p for p in all_photos}
        rows = [by_id[pid] for pid in payload.photo_ids if pid in by_id]
    else:
        rows = sorted(
            all_photos,
            key=lambda r: (
                r["day_number"] if r.get("day_number") is not None else 9999,
                int(r["id"]),
            ),
        )

    if not rows:
        raise HTTPException(status_code=400, detail="コラージュを作成する写真がありません。")

    image_bytes_list: list[bytes] = []
    for r in rows:
        data = repo.read_photo_bytes(r["file_path"])
        if data:
            image_bytes_list.append(data)

    title = payload.headline.strip() or payload.title.strip() or trip["title"]
    subtitle = payload.date_text.strip() or payload.subtitle.strip()
    if not subtitle and trip["destination"]:
        subtitle = trip["destination"]

    try:
        png_bytes = generate_collage(
            image_bytes_list=image_bytes_list,
            template=payload.template,
            date_text=payload.date_text,
            headline=payload.headline,
            article_body=payload.article_body,
            photo_captions=payload.photo_captions,
            footer_memo=payload.footer_memo,
            border_size=payload.border_size,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return png_bytes, title, subtitle


@router.post("/api/trips/{trip_id}/collage")
def create_collage(trip_id: int, payload: CollageRequest):
    repo = get_repository()
    trip = repo.get_trip(trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    png_bytes, _, _ = _render_collage_png(repo, trip, payload)
    return Response(content=png_bytes, media_type="image/png")


@router.get("/api/trips/{trip_id}/collages", response_model=list[CollageResponse])
def list_collages(trip_id: int):
    repo = get_repository()
    if not repo.get_trip(trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    rows = repo.list_collages(trip_id)
    return [_collage_row_to_response(r) for r in rows]


@router.post(
    "/api/trips/{trip_id}/collages",
    response_model=CollageResponse,
    status_code=status.HTTP_201_CREATED,
)
def save_collage(trip_id: int, payload: CollageRequest):
    repo = get_repository()
    trip = repo.get_trip(trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    png_bytes, title, subtitle = _render_collage_png(repo, trip, payload)
    saved = repo.save_collage(
        trip_id=trip_id,
        title=title,
        subtitle=subtitle,
        template=payload.template,
        theme=payload.border_size if payload.template == "black_grid" else (payload.theme or ""),
        raw_bytes=png_bytes,
    )
    return _collage_row_to_response(saved)


@router.delete("/api/collages/{collage_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_collage(collage_id: int):
    repo = get_repository()
    if not repo.get_collage(collage_id):
        raise HTTPException(status_code=404, detail="Collage not found")
    repo.delete_collage(collage_id)
