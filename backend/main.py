"""FastAPI application entry point supporting both SQLite and Supabase backends."""

from __future__ import annotations

import mimetypes
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.config import get_supabase_settings
from backend.db import get_db_path, init_db
from backend.repository import (
    SqliteRepository,
    StorageRepositoryError,
    SupabaseRepository,
    get_repository,
)
from backend.routers import bookings, collaboration, photos, regions, trips, wish_items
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


@app.exception_handler(StorageRepositoryError)
async def handle_storage_error(_request: Request, exc: StorageRepositoryError):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.get("/api/health")
def health_check():
    return {"status": "ok"}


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
    return Response(content=data, media_type=media_type)


app.include_router(collaboration.router)
app.include_router(trips.router)
app.include_router(wish_items.router)
app.include_router(bookings.router)
app.include_router(photos.router)
app.include_router(regions.router)
