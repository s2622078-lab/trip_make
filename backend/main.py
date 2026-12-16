"""FastAPI application entry point."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from backend.db import get_uploads_dir, init_db
from backend.routers import bookings, collaboration, photos, regions, trips, wish_items


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="ゆる旅プランナー API",
    version="0.1.0",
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


@app.get("/api/health")
def health_check():
    return {"status": "ok"}


@app.get("/api/uploads/{trip_id}/{filename}")
def serve_upload(trip_id: int, filename: str):
    uploads_root = get_uploads_dir().resolve()
    target = (uploads_root / str(trip_id) / filename).resolve()
    if uploads_root not in target.parents or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(target)


app.include_router(trips.router)
app.include_router(collaboration.router)
app.include_router(wish_items.router)
app.include_router(bookings.router)
app.include_router(photos.router)
app.include_router(regions.router)
