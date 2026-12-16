"""Idempotent synchronization from local SQLite + uploads to Supabase."""

from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Any

from backend.repository import SqliteRepository, SupabaseRepository


def sync_sqlite_to_supabase(
    sqlite_repo: SqliteRepository,
    supabase_repo: SupabaseRepository,
) -> dict[str, Any]:
    """Push local SQLite trips, members, comments, items, and photos to Supabase idempotently."""
    local_trips = sqlite_repo.list_trips()
    synced_trips = 0
    synced_wishes = 0
    synced_bookings = 0
    synced_candidates = 0
    synced_photos = 0
    synced_regions = 0
    share_ids: list[str] = []
    trip_id_map: dict[int, int] = {}

    for lt in local_trips:
        code = lt["share_code"] or lt["share_id"]
        share_ids.append(code)
        remote_trip = supabase_repo.get_trip_by_share_id(code)
        if remote_trip is None:
            remote_trip = supabase_repo.create_trip(lt)
            synced_trips += 1
        else:
            remote_trip = supabase_repo.update_trip(remote_trip["id"], lt)
            synced_trips += 1

        remote_tid = remote_trip["id"]
        local_tid = lt["id"]
        trip_id_map[local_tid] = remote_tid

        # Members
        for m in sqlite_repo.list_members(local_tid):
            supabase_repo.add_member(
                remote_tid, m["name"], m["role"], ignore_existing=True
            )

        # Comments
        existing_comments = {
            (c["author_name"], c["body"])
            for c in supabase_repo.list_comments(remote_tid)
        }
        for c in sqlite_repo.list_comments(local_tid):
            sig = (c["author_name"], c["body"])
            if sig not in existing_comments:
                supabase_repo.add_comment(remote_tid, c["author_name"], c["body"])
                existing_comments.add(sig)

        # Date candidates
        for cand in sqlite_repo.list_date_candidates(local_tid):
            supabase_repo.upsert_date_candidate(remote_tid, cand)
            synced_candidates += 1

        # Wish items
        existing_wishes = {
            (w["category"], w["name"], w.get("assigned_day"))
            for w in supabase_repo.list_wish_items(remote_tid)
        }
        for w in sqlite_repo.list_wish_items(local_tid):
            sig = (w["category"], w["name"], w.get("assigned_day"))
            if sig not in existing_wishes:
                supabase_repo.create_wish_item(remote_tid, w)
                existing_wishes.add(sig)
                synced_wishes += 1

        # Bookings
        existing_bookings = {
            (b["type"], b["title"], b.get("date"), b["cost"])
            for b in supabase_repo.list_bookings(remote_tid)
        }
        for b in sqlite_repo.list_bookings(local_tid):
            sig = (b["type"], b["title"], b.get("date"), b["cost"])
            if sig not in existing_bookings:
                supabase_repo.create_booking(remote_tid, b)
                existing_bookings.add(sig)
                synced_bookings += 1

        # Photos
        existing_photos = {
            (p["original_filename"], p.get("taken_at"))
            for p in supabase_repo.list_photos(remote_tid)
        }
        for ph in sqlite_repo.list_photos(local_tid):
            sig = (ph["original_filename"], ph.get("taken_at"))
            if sig in existing_photos:
                continue
            raw_bytes = sqlite_repo.read_photo_bytes(ph["file_path"])
            if not raw_bytes:
                continue
            ext = Path(ph["original_filename"]).suffix.lower() or ".jpg"
            mime = mimetypes.guess_type(ph["original_filename"])[0] or "image/jpeg"
            supabase_repo.save_photo(
                trip_id=remote_tid,
                day_number=ph.get("day_number"),
                orig_name=ph["original_filename"],
                ext=ext,
                content_type=mime,
                raw_bytes=raw_bytes,
                exif={
                    "latitude": ph.get("latitude"),
                    "longitude": ph.get("longitude"),
                    "taken_at": ph.get("taken_at"),
                },
                detected_code=ph.get("detected_region_code"),
            )
            existing_photos.add(sig)
            synced_photos += 1

    # Visited regions
    for reg in sqlite_repo.list_visited_regions():
        local_tid = reg.get("trip_id")
        mapped_tid = trip_id_map.get(local_tid) if local_tid is not None else None
        if local_tid is not None and mapped_tid is None:
            continue
        supabase_repo.add_visited_region(
            code=reg["region_code"],
            name=reg["region_name"],
            trip_id=mapped_tid,
            source=reg["source"],
            user_id=reg.get("user_id") or "local",
        )
        synced_regions += 1

    return {
        "synced_trips": synced_trips,
        "synced_wish_items": synced_wishes,
        "synced_bookings": synced_bookings,
        "synced_candidates": synced_candidates,
        "synced_photos": synced_photos,
        "synced_regions": synced_regions,
        "share_ids": share_ids,
    }
