"""FastAPI application entry point supporting both SQLite and Supabase backends."""

from __future__ import annotations

import mimetypes
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend import revisions
from backend.config import get_supabase_settings
from backend.db import get_db_path, init_db
from backend.repository import (
    SqliteRepository,
    StorageRepositoryError,
    SupabaseRepository,
    get_repository,
)
from backend.routers import auth, bookings, collaboration, photos, regions, trips, wish_items
from backend.schemas import SyncSummaryResponse
from backend.services.supabase_sync import sync_sqlite_to_supabase


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_supabase_settings()
    if not settings.enabled or get_db_path().exists():
        init_db()
    yield


app = FastAPI(
    title="ゆる旅プランナー API",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8501",
        "http://127.0.0.1:8501",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_READONLY_POST_PATHS = {
    "/api/wish-items/parse-url",
    "/api/bookings/parse",
}
_TRIP_SUB_RE = re.compile(r"^/api/trips/(\d+)(?:/([a-z-]+))?")


def _record_mutation_revisions(method: str, path: str) -> None:
    if method not in _MUTATING_METHODS:
        return
    if method == "POST" and (path in _READONLY_POST_PATHS or path.endswith("/collage")):
        return
    if path == "/api/sync/sqlite-to-supabase" or path.startswith("/api/auth/"):
        revisions.bump("all")
        return
    if path == "/api/trips":
        revisions.bump("trips")
        return
    if path == "/api/trips/join":
        revisions.bump_many(("trips", None), ("members", None), ("share_info", None))
        return
    if path.startswith("/api/visited-regions"):
        revisions.bump("visited_regions")
        return
    if path.startswith("/api/wish-items/"):
        revisions.bump_many(("wish_items", None), ("summary", None), ("recommendations", None))
        return
    if path.startswith("/api/bookings/"):
        revisions.bump_many(("bookings", None), ("summary", None))
        return
    if path.startswith("/api/photos/"):
        revisions.bump_many(("photos", None), ("trips", None))
        return
    if path.startswith("/api/collages/"):
        revisions.bump("collages")
        return

    match = _TRIP_SUB_RE.match(path)
    if not match:
        return
    trip_id = int(match.group(1))
    sub = match.group(2)
    if sub is None:
        if method == "DELETE":
            revisions.bump_many(
                ("trips", None),
                ("trip", trip_id),
                ("visited_regions", None),
                ("photos", trip_id),
                ("collages", trip_id),
                ("bookings", trip_id),
                ("wish_items", trip_id),
                ("members", trip_id),
                ("comments", trip_id),
                ("summary", trip_id),
                ("date_patterns", trip_id),
                ("recommendations", trip_id),
                ("share_info", trip_id),
            )
        else:
            revisions.bump_many(
                ("trips", None),
                ("trip", trip_id),
                ("date_patterns", trip_id),
                ("summary", trip_id),
                ("recommendations", trip_id),
                ("share_info", trip_id),
            )
    elif sub == "date-candidates":
        revisions.bump("date_patterns", trip_id)
    elif sub == "wish-items":
        revisions.bump_many(
            ("wish_items", trip_id),
            ("summary", trip_id),
            ("recommendations", trip_id),
        )
    elif sub == "bookings":
        revisions.bump_many(("bookings", trip_id), ("summary", trip_id))
    elif sub == "photos":
        revisions.bump_many(("photos", trip_id), ("visited_regions", None))
    elif sub == "collages":
        revisions.bump("collages", trip_id)
    elif sub == "members":
        revisions.bump_many(("members", trip_id), ("share_info", trip_id))
    elif sub == "leave":
        revisions.bump_many(("trips", None), ("members", trip_id), ("share_info", trip_id))
    elif sub == "comments":
        revisions.bump("comments", trip_id)
    elif sub == "flight-search":
        revisions.bump_many(("trips", None), ("trip", trip_id))


@app.middleware("http")
async def track_resource_revisions(request: Request, call_next):
    response = await call_next(request)
    if response.status_code < 400:
        _record_mutation_revisions(request.method, request.url.path)
    return response


@app.exception_handler(StorageRepositoryError)
async def handle_storage_error(_request: Request, exc: StorageRepositoryError):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.get("/api/health")
def health_check():
    return {"status": "ok"}


@app.get("/api/revisions")
def get_revisions():
    return revisions.snapshot()


@app.get("/api/storage-info")
def storage_info():
    settings = get_supabase_settings()
    db_path = get_db_path()
    has_local = db_path.is_file() and db_path.stat().st_size > 0
    return {
        "storage_mode": "supabase" if settings.enabled else "sqlite",
        "has_local_sqlite": has_local,
        "app_public_url": settings.app_public_url,
    }


@app.post("/api/sync/sqlite-to-supabase", response_model=SyncSummaryResponse)
def sync_local_to_supabase():
    settings = get_supabase_settings()
    if not settings.enabled:
        raise HTTPException(
            status_code=400,
            detail="SUPABASE_URL と SUPABASE_KEY が設定されていないため同期できません。",
        )
    if not get_db_path().is_file():
        raise HTTPException(
            status_code=404,
            detail="ローカルの SQLite データ (trip_make.db) が見つかりません。",
        )
    sqlite_repo = SqliteRepository()
    supabase_repo = SupabaseRepository(settings)
    return sync_sqlite_to_supabase(sqlite_repo, supabase_repo)


@app.get("/api/uploads/{trip_id}/{filename}")
def serve_upload(trip_id: int, filename: str):
    if "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=404, detail="File not found")
    repo = get_repository()
    data = repo.read_photo_bytes(f"{trip_id}/{filename}")
    if data is None:
        raise HTTPException(status_code=404, detail="File not found")
    media_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    return Response(
        content=data,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )


app.include_router(auth.router)
app.include_router(collaboration.router)
app.include_router(trips.router)
app.include_router(wish_items.router)
app.include_router(bookings.router)
app.include_router(photos.router)
app.include_router(regions.router)
