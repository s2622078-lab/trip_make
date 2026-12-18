"""Client wrapper with incremental resource caching, revision sync, and connection pooling."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

import httpx

_ASGI_INIT_DONE = False
_HTTP_CLIENT_LOCK = threading.Lock()
_HTTP_POOLED_CLIENTS: dict[str, httpx.Client] = {}


def _get_pooled_http_client(base_url: str) -> httpx.Client:
    with _HTTP_CLIENT_LOCK:
        client = _HTTP_POOLED_CLIENTS.get(base_url)
        if client is None or client.is_closed:
            client = httpx.Client(
                base_url=base_url,
                timeout=30.0,
                limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
            )
            _HTTP_POOLED_CLIENTS[base_url] = client
        return client


def extract_share_id_from_input(raw: str) -> str:
    """Extract a trip share_code/share_id from either a pasted code or a full shared URL."""
    cleaned = raw.strip()
    if not cleaned:
        return ""
    if (
        "://" in cleaned
        or cleaned.startswith("?")
        or "share=" in cleaned
        or "invite=" in cleaned
        or "trip=" in cleaned
    ):
        parsed = urlparse(
            cleaned if "://" in cleaned else f"http://placeholder/{cleaned.lstrip('/')}"
        )
        qs = parse_qs(parsed.query)
        if qs.get("invite"):
            return qs["invite"][0].strip()
        if qs.get("share"):
            return qs["share"][0].strip()
        if qs.get("trip") and not qs["trip"][0].strip().isdigit():
            return qs["trip"][0].strip()
    return cleaned


async def _dispatch_inprocess_asgi(
    method: str, path: str, timeout: float, **kwargs: Any
) -> httpx.Response:
    global _ASGI_INIT_DONE
    from backend.config import get_supabase_settings
    from backend.db import get_db_path, init_db
    from backend.main import app as backend_app

    if not _ASGI_INIT_DONE:
        settings = get_supabase_settings()
        if not settings.enabled or get_db_path().exists():
            init_db()
        _ASGI_INIT_DONE = True

    transport = httpx.ASGITransport(app=backend_app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://inprocess", timeout=timeout
    ) as client:
        return await client.request(method, path, **kwargs)


def _run_inprocess_request(
    method: str, path: str, timeout: float, **kwargs: Any
) -> httpx.Response:
    try:
        asyncio.get_running_loop()
        has_loop = True
    except RuntimeError:
        has_loop = False

    if not has_loop:
        return asyncio.run(_dispatch_inprocess_asgi(method, path, timeout, **kwargs))

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            asyncio.run, _dispatch_inprocess_asgi(method, path, timeout, **kwargs)
        )
        return future.result()


def _clone_cached(val: Any) -> Any:
    if isinstance(val, (bytes, bytearray, str, int, float, bool)) or val is None:
        return val
    return copy.deepcopy(val)


class ApiClientError(RuntimeError):
    """Raised when the backend API returns an error or is unreachable."""


class ApiClient:
    """FastAPI client with session-scoped incremental caching and granular invalidation."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 15.0,
        *,
        auth_token: str | None = None,
        use_session_cache: bool = True,
    ) -> None:
        raw_env_url = os.environ.get("API_BASE_URL", "").strip()
        explicit_url = (base_url or raw_env_url).rstrip("/")
        self.use_inprocess = not bool(explicit_url)
        self.base_url = explicit_url or "http://inprocess"
        self.timeout = timeout
        self.auth_token: str | None = (auth_token or "").strip() or None
        self.allowed_trip_ids: list[int] | None = None
        self._use_session_cache = use_session_cache
        self._local_cache: dict[str, Any] = {
            "entries": {},
            "revisions": {},
            "ttl": None,
        }

    def set_auth_token(self, token: str | None) -> None:
        clean = (token or "").strip() or None
        if clean != self.auth_token:
            self.auth_token = clean

    def _auth_scope_key(self) -> str:
        if not self.auth_token:
            return "guest"
        return hashlib.sha256(self.auth_token.encode("utf-8")).hexdigest()[:12]

    def _with_auth_headers(
        self, extra: dict[str, str] | None = None
    ) -> dict[str, str] | None:
        headers: dict[str, str] = {}
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"
        if extra:
            headers.update(extra)
        return headers or None

    # --- Incremental Cache Helpers ---
    def _cache_store(self) -> dict[str, Any]:
        if self._use_session_cache:
            try:
                import streamlit as st
                from streamlit.runtime.scriptrunner import get_script_run_ctx

                if get_script_run_ctx() is not None:
                    store = st.session_state.get("_tm_api_cache")
                    if not isinstance(store, dict):
                        store = {"entries": {}, "revisions": {}, "ttl": None}
                        st.session_state["_tm_api_cache"] = store
                    return store
            except Exception:
                pass
        return self._local_cache

    def set_cloud_ttl(self, ttl_seconds: float | None) -> None:
        """Configure optional TTL (e.g. 60s in multi-user Supabase mode) for cached reads."""
        self._cache_store()["ttl"] = ttl_seconds

    def _cached_get(
        self,
        cache_key: str,
        tags: tuple[str, ...],
        loader: Callable[[], Any],
        *,
        immutable: bool = False,
    ) -> Any:
        store = self._cache_store()
        entries: dict[str, tuple[Any, float, tuple[str, ...]]] = store["entries"]
        ttl: float | None = None if immutable else store.get("ttl")

        hit = entries.get(cache_key)
        if hit is not None:
            val, ts, _ = hit
            if ttl is None or (time.monotonic() - ts) < ttl:
                return _clone_cached(val)

        val = loader()
        entries[cache_key] = (_clone_cached(val), time.monotonic(), tags)
        return val

    def invalidate_tags(self, *tags: str) -> int:
        """Evict only cached entries matching any of the given tags."""
        tag_set = {t for t in tags if t}
        if not tag_set:
            return 0
        entries: dict[str, tuple[Any, float, tuple[str, ...]]] = self._cache_store()["entries"]
        to_delete = [
            key
            for key, (_, _, entry_tags) in entries.items()
            if any(t in tag_set for t in entry_tags)
        ]
        for key in to_delete:
            entries.pop(key, None)
        return len(to_delete)

    def invalidate_all(self, *, keep_static: bool = True) -> None:
        """Clear all dynamic cached entries (e.g. on manual refresh button click)."""
        store = self._cache_store()
        entries: dict[str, tuple[Any, float, tuple[str, ...]]] = store["entries"]
        if keep_static:
            static_tags = {"prefectures", "health", "storage_info"}
            to_delete = [
                key
                for key, (_, _, entry_tags) in entries.items()
                if not any(t in static_tags for t in entry_tags)
                and not any(t.startswith("photo_bytes:") for t in entry_tags)
            ]
            for key in to_delete:
                entries.pop(key, None)
        else:
            entries.clear()
        store["revisions"] = {}

    def sync_revisions(self) -> list[str]:
        """Fetch tiny backend revision map and evict ONLY resources whose revision changed."""
        try:
            latest = self._request("GET", "/api/revisions")
        except ApiClientError:
            return []
        if not isinstance(latest, dict):
            return []

        store = self._cache_store()
        prev: dict[str, int] = store["revisions"]
        if not prev:
            store["revisions"] = dict(latest)
            return []

        changed = [k for k, v in latest.items() if prev.get(k) != v]
        store["revisions"] = dict(latest)
        if not changed:
            return []
        if "all" in changed:
            self.invalidate_all(keep_static=True)
        else:
            self.invalidate_tags(*changed)
        return changed

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        req_timeout = kwargs.pop("timeout", self.timeout)
        if self.auth_token:
            hdrs = dict(kwargs.get("headers") or {})
            hdrs.setdefault("Authorization", f"Bearer {self.auth_token}")
            kwargs["headers"] = hdrs
        try:
            if self.use_inprocess:
                resp = _run_inprocess_request(method, path, req_timeout, **kwargs)
            else:
                client = _get_pooled_http_client(self.base_url)
                resp = client.request(method, path, timeout=req_timeout, **kwargs)
        except httpx.RequestError as exc:
            raise ApiClientError(
                f"バックエンドAPI ({self.base_url}) に接続できません。サーバーが起動しているか確認してください。"
            ) from exc

        if resp.status_code >= 400:
            detail = resp.text
            try:
                data = resp.json()
                detail = data.get("detail", detail)
            except Exception:
                pass
            raise ApiClientError(f"APIエラー ({resp.status_code}): {detail}")

        if resp.status_code == 204 or not resp.content:
            return None

        content_type = resp.headers.get("content-type", "")
        if "application/json" in content_type:
            return resp.json()
        return resp.content

    def health(self) -> bool:
        store = self._cache_store()
        entries = store["entries"]
        hit = entries.get("health")
        if hit is not None and hit[0] is True:
            return True
        try:
            data = self._request("GET", "/api/health")
            ok = bool(data and data.get("status") == "ok")
            if ok:
                entries["health"] = (True, time.monotonic(), ("health",))
            return ok
        except ApiClientError:
            return False

    def storage_info(self) -> dict[str, Any]:
        def _load() -> dict[str, Any]:
            try:
                data = self._request("GET", "/api/storage-info")
                if isinstance(data, dict):
                    return data
            except ApiClientError:
                pass
            return {
                "storage_mode": "sqlite",
                "has_local_sqlite": False,
                "app_public_url": "",
            }

        return self._cached_get("storage_info", ("storage_info",), _load, immutable=True)

    def sync_sqlite_to_supabase(self) -> dict[str, Any]:
        res = self._request("POST", "/api/sync/sqlite-to-supabase", timeout=60.0)
        self.invalidate_all(keep_static=True)
        return res

    # --- Authentication ---
    def register(
        self,
        username: str,
        password: str,
        display_name: str = "",
        claim_share_codes: list[str] | None = None,
    ) -> dict[str, Any]:
        res = self._request(
            "POST",
            "/api/auth/register",
            json={
                "username": username,
                "password": password,
                "display_name": display_name,
                "claim_share_codes": claim_share_codes or [],
            },
        )
        if isinstance(res, dict) and res.get("token"):
            self.set_auth_token(res["token"])
        self.invalidate_all(keep_static=True)
        return res

    def login(
        self,
        username: str,
        password: str,
        claim_share_codes: list[str] | None = None,
    ) -> dict[str, Any]:
        res = self._request(
            "POST",
            "/api/auth/login",
            json={
                "username": username,
                "password": password,
                "claim_share_codes": claim_share_codes or [],
            },
        )
        if isinstance(res, dict) and res.get("token"):
            self.set_auth_token(res["token"])
        self.invalidate_all(keep_static=True)
        return res

    def logout(self) -> None:
        hdrs = self._with_auth_headers()
        kwargs: dict[str, Any] = {"headers": hdrs} if hdrs else {}
        try:
            self._request("POST", "/api/auth/logout", **kwargs)
        finally:
            self.set_auth_token(None)
            self.invalidate_all(keep_static=True)

    def get_me(self) -> dict[str, Any]:
        hdrs = self._with_auth_headers()
        kwargs: dict[str, Any] = {"headers": hdrs} if hdrs else {}
        return self._request("GET", "/api/auth/me", **kwargs)

    def claim_trips(self, share_codes: list[str]) -> dict[str, Any]:
        hdrs = self._with_auth_headers()
        kwargs: dict[str, Any] = {"headers": hdrs} if hdrs else {}
        res = self._request(
            "POST",
            "/api/auth/trips/claim",
            json={"share_codes": share_codes},
            **kwargs,
        )
        self.invalidate_tags("trips")
        return res

    def delete_account(self, password: str) -> None:
        hdrs = self._with_auth_headers()
        kwargs: dict[str, Any] = {"headers": hdrs} if hdrs else {}
        self._request(
            "POST",
            "/api/auth/delete-account",
            json={"password": password},
            **kwargs,
        )
        self.set_auth_token(None)
        self.invalidate_all(keep_static=True)

    # --- Trips ---
    def list_trips(self, share_ids: list[str] | None = None) -> list[dict[str, Any]]:
        scope = self._auth_scope_key()
        hdrs = self._with_auth_headers()
        extra_kw: dict[str, Any] = {"headers": hdrs} if hdrs else {}
        if share_ids is not None:
            joined = ",".join(s.strip() for s in share_ids if s and s.strip())
            key = f"trips:{scope}:shares:{joined}"
            return self._cached_get(
                key,
                ("trips",),
                lambda: self._request(
                    "GET", "/api/trips", params={"share_ids": joined}, **extra_kw
                ),
            )
        return self._cached_get(
            f"trips:{scope}:all",
            ("trips",),
            lambda: self._request("GET", "/api/trips", **extra_kw),
        )

    def get_trip(self, trip_id: int) -> dict[str, Any]:
        return self._cached_get(
            f"trip:{trip_id}",
            ("trip", f"trip:{trip_id}"),
            lambda: self._request("GET", f"/api/trips/{trip_id}"),
        )

    def get_trip_by_share_id(self, share_id: str) -> dict[str, Any]:
        clean = share_id.strip()
        hdrs = self._with_auth_headers()
        extra_kw: dict[str, Any] = {"headers": hdrs} if hdrs else {}
        res = self._cached_get(
            f"trip_share:{self._auth_scope_key()}:{clean.upper()}",
            ("trips", f"trip_share:{clean.upper()}"),
            lambda: self._request("GET", f"/api/trips/by-share/{clean}", **extra_kw),
        )
        if self.auth_token:
            self.invalidate_tags("trips")
        return res

    def create_trip(self, payload: dict[str, Any]) -> dict[str, Any]:
        hdrs = self._with_auth_headers()
        extra_kw: dict[str, Any] = {"headers": hdrs} if hdrs else {}
        created = self._request("POST", "/api/trips", json=payload, **extra_kw)
        self.invalidate_tags("trips")
        return created

    def update_trip(self, trip_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        updated = self._request("PATCH", f"/api/trips/{trip_id}", json=payload)
        self.invalidate_tags(
            "trips",
            f"trip:{trip_id}",
            f"date_patterns:{trip_id}",
            f"summary:{trip_id}",
            f"recommendations:{trip_id}",
            f"share_info:{trip_id}",
        )
        return updated

    def delete_trip(self, trip_id: int) -> None:
        self._request("DELETE", f"/api/trips/{trip_id}")
        self.invalidate_tags(
            "trips",
            f"trip:{trip_id}",
            "visited_regions",
            f"photos:{trip_id}",
            f"bookings:{trip_id}",
            f"wish_items:{trip_id}",
            f"members:{trip_id}",
            f"comments:{trip_id}",
            f"summary:{trip_id}",
            f"date_patterns:{trip_id}",
            f"recommendations:{trip_id}",
            f"share_info:{trip_id}",
        )

    def get_date_patterns(self, trip_id: int) -> list[dict[str, Any]]:
        return self._cached_get(
            f"date_patterns:{trip_id}",
            ("date_patterns", f"date_patterns:{trip_id}"),
            lambda: self._request("GET", f"/api/trips/{trip_id}/date-patterns"),
        )

    def upsert_date_candidate(self, trip_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        res = self._request("PUT", f"/api/trips/{trip_id}/date-candidates", json=payload)
        self.invalidate_tags(f"date_patterns:{trip_id}")
        return res

    def get_summary(self, trip_id: int) -> dict[str, Any]:
        return self._cached_get(
            f"summary:{trip_id}",
            ("summary", f"summary:{trip_id}"),
            lambda: self._request("GET", f"/api/trips/{trip_id}/summary"),
        )

    def get_recommendations(self, trip_id: int) -> dict[str, Any]:
        return self._cached_get(
            f"recommendations:{trip_id}",
            ("recommendations", f"recommendations:{trip_id}"),
            lambda: self._request("GET", f"/api/trips/{trip_id}/recommendations"),
        )

    def search_flights(self, trip_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        res = self._request(
            "POST",
            f"/api/trips/{trip_id}/flight-search",
            json=payload,
            timeout=60.0,
        )
        self.invalidate_tags("trips", f"trip:{trip_id}")
        return res

    # --- Wish Items ---
    def list_wish_items(self, trip_id: int) -> list[dict[str, Any]]:
        return self._cached_get(
            f"wish_items:{trip_id}",
            ("wish_items", f"wish_items:{trip_id}"),
            lambda: self._request("GET", f"/api/trips/{trip_id}/wish-items"),
        )

    def create_wish_item(self, trip_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        res = self._request("POST", f"/api/trips/{trip_id}/wish-items", json=payload)
        self.invalidate_tags(
            f"wish_items:{trip_id}",
            f"summary:{trip_id}",
            f"recommendations:{trip_id}",
        )
        return res

    def update_wish_item(self, item_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        res = self._request("PATCH", f"/api/wish-items/{item_id}", json=payload)
        tid = res.get("trip_id") if isinstance(res, dict) else None
        if tid is not None:
            self.invalidate_tags(
                f"wish_items:{tid}",
                f"summary:{tid}",
                f"recommendations:{tid}",
            )
        else:
            self.invalidate_tags("wish_items", "summary", "recommendations")
        return res

    def delete_wish_item(self, item_id: int, trip_id: int | None = None) -> None:
        self._request("DELETE", f"/api/wish-items/{item_id}")
        if trip_id is not None:
            self.invalidate_tags(
                f"wish_items:{trip_id}",
                f"summary:{trip_id}",
                f"recommendations:{trip_id}",
            )
        else:
            self.invalidate_tags("wish_items", "summary", "recommendations")

    def parse_wish_url(self, text: str) -> dict[str, Any]:
        return self._request("POST", "/api/wish-items/parse-url", json={"text": text})

    # --- Bookings ---
    def list_bookings(self, trip_id: int) -> list[dict[str, Any]]:
        return self._cached_get(
            f"bookings:{trip_id}",
            ("bookings", f"bookings:{trip_id}"),
            lambda: self._request("GET", f"/api/trips/{trip_id}/bookings"),
        )

    def create_booking(self, trip_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        res = self._request("POST", f"/api/trips/{trip_id}/bookings", json=payload)
        self.invalidate_tags(f"bookings:{trip_id}", f"summary:{trip_id}")
        return res

    def update_booking(self, booking_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        res = self._request("PATCH", f"/api/bookings/{booking_id}", json=payload)
        tid = res.get("trip_id") if isinstance(res, dict) else None
        if tid is not None:
            self.invalidate_tags(f"bookings:{tid}", f"summary:{tid}")
        else:
            self.invalidate_tags("bookings", "summary")
        return res

    def delete_booking(self, booking_id: int, trip_id: int | None = None) -> None:
        self._request("DELETE", f"/api/bookings/{booking_id}")
        if trip_id is not None:
            self.invalidate_tags(f"bookings:{trip_id}", f"summary:{trip_id}")
        else:
            self.invalidate_tags("bookings", "summary")

    def parse_booking(self, text: str) -> dict[str, Any]:
        return self._request("POST", "/api/bookings/parse", json={"text": text})

    # --- Photos & Collage ---
    def list_photos(self, trip_id: int, day_number: int | None = None) -> list[dict[str, Any]]:
        params = {"day_number": day_number} if day_number is not None else None
        key = f"photos:{trip_id}:{day_number if day_number is not None else 'all'}"
        return self._cached_get(
            key,
            ("photos", f"photos:{trip_id}"),
            lambda: self._request("GET", f"/api/trips/{trip_id}/photos", params=params),
        )

    def upload_photo(
        self,
        trip_id: int,
        filename: str,
        content: bytes,
        content_type: str,
        day_number: int | None = None,
    ) -> dict[str, Any]:
        data = {"day_number": str(day_number)} if day_number is not None else {}
        files = {"file": (filename, content, content_type)}
        res = self._request("POST", f"/api/trips/{trip_id}/photos", data=data, files=files)
        self.invalidate_tags(f"photos:{trip_id}", "visited_regions")
        return res

    def delete_photo(self, photo_id: int, trip_id: int | None = None) -> None:
        self._request("DELETE", f"/api/photos/{photo_id}")
        if trip_id is not None:
            self.invalidate_tags(f"photos:{trip_id}", "trips", f"trip:{trip_id}")
        else:
            self.invalidate_tags("photos", "trips", "trip")

    def fetch_photo_bytes(self, image_url: str) -> bytes:
        return self._cached_get(
            f"photo_bytes:{image_url}",
            (f"photo_bytes:{image_url}",),
            lambda: self._request("GET", image_url),
            immutable=True,
        )

    def create_collage(self, trip_id: int, payload: dict[str, Any]) -> bytes:
        return self._request("POST", f"/api/trips/{trip_id}/collage", json=payload, timeout=30.0)

    def list_collages(self, trip_id: int) -> list[dict[str, Any]]:
        return self._cached_get(
            f"collages:{trip_id}",
            ("collages", f"collages:{trip_id}"),
            lambda: self._request("GET", f"/api/trips/{trip_id}/collages"),
        )

    def save_collage(self, trip_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        res = self._request("POST", f"/api/trips/{trip_id}/collages", json=payload, timeout=30.0)
        self.invalidate_tags(f"collages:{trip_id}")
        return res

    def delete_collage(self, collage_id: int, trip_id: int | None = None) -> None:
        self._request("DELETE", f"/api/collages/{collage_id}")
        if trip_id is not None:
            self.invalidate_tags(f"collages:{trip_id}")
        else:
            self.invalidate_tags("collages")

    # --- Regions ---
    def list_prefectures(self) -> list[dict[str, Any]]:
        return self._cached_get(
            "prefectures",
            ("prefectures",),
            lambda: self._request("GET", "/api/prefectures"),
            immutable=True,
        )

    def list_visited_regions(
        self,
        trip_id: int | None = None,
        trip_ids: list[int] | None = None,
    ) -> list[dict[str, Any]]:
        if trip_id is not None:
            return self._cached_get(
                f"visited_regions:trip:{trip_id}",
                ("visited_regions",),
                lambda: self._request("GET", "/api/visited-regions", params={"trip_id": trip_id}),
            )
        effective_ids = trip_ids if trip_ids is not None else self.allowed_trip_ids
        if effective_ids is not None:
            joined = ",".join(str(i) for i in effective_ids)
            return self._cached_get(
                f"visited_regions:ids:{joined}",
                ("visited_regions",),
                lambda: self._request("GET", "/api/visited-regions", params={"trip_ids": joined}),
            )
        return self._cached_get(
            "visited_regions:all",
            ("visited_regions",),
            lambda: self._request("GET", "/api/visited-regions"),
        )

    def add_visited_region(self, region_code: str, trip_id: int | None = None) -> dict[str, Any]:
        res = self._request(
            "POST",
            "/api/visited-regions",
            json={"region_code": region_code, "trip_id": trip_id},
        )
        self.invalidate_tags("visited_regions")
        return res

    def delete_visited_region(self, region_id: int) -> None:
        self._request("DELETE", f"/api/visited-regions/{region_id}")
        self.invalidate_tags("visited_regions")

    # --- Collaboration & Sharing ---
    def get_trip_share(self, trip_id: int) -> dict[str, Any]:
        return self._cached_get(
            f"share_info:{trip_id}",
            ("share_info", f"share_info:{trip_id}"),
            lambda: self._request("GET", f"/api/trips/{trip_id}/share"),
        )

    def join_trip(
        self, share_code: str, member_name: str, role: str = "メンバー"
    ) -> dict[str, Any]:
        clean_code = extract_share_id_from_input(share_code)
        hdrs = self._with_auth_headers()
        extra_kw: dict[str, Any] = {"headers": hdrs} if hdrs else {}
        res = self._request(
            "POST",
            "/api/trips/join",
            json={"share_code": clean_code, "member_name": member_name, "role": role},
            **extra_kw,
        )
        tid = res.get("trip", {}).get("id") if isinstance(res, dict) else None
        if tid is not None:
            self.invalidate_tags("trips", f"members:{tid}", f"share_info:{tid}")
        else:
            self.invalidate_tags("trips", "members", "share_info")
        return res

    def leave_trip(self, trip_id: int, member_name: str = "") -> None:
        hdrs = self._with_auth_headers()
        extra_kw: dict[str, Any] = {"headers": hdrs} if hdrs else {}
        self._request(
            "POST",
            f"/api/trips/{trip_id}/leave",
            json={"member_name": member_name},
            **extra_kw,
        )
        self.invalidate_tags(
            "trips",
            f"members:{trip_id}",
            f"share_info:{trip_id}",
            "visited_regions",
        )

    def list_members(self, trip_id: int) -> list[dict[str, Any]]:
        return self._cached_get(
            f"members:{trip_id}",
            ("members", f"members:{trip_id}"),
            lambda: self._request("GET", f"/api/trips/{trip_id}/members"),
        )

    def add_member(
        self, trip_id: int, name: str, role: str = "メンバー"
    ) -> dict[str, Any]:
        res = self._request(
            "POST",
            f"/api/trips/{trip_id}/members",
            json={"name": name, "role": role},
        )
        self.invalidate_tags(f"members:{trip_id}", f"share_info:{trip_id}")
        return res

    def update_member(
        self, trip_id: int, member_id: int, payload: dict[str, Any]
    ) -> dict[str, Any]:
        res = self._request(
            "PATCH", f"/api/trips/{trip_id}/members/{member_id}", json=payload
        )
        self.invalidate_tags(f"members:{trip_id}", f"share_info:{trip_id}")
        return res

    def update_member_plan(
        self, trip_id: int, member_id: int, payload: dict[str, Any]
    ) -> dict[str, Any]:
        res = self._request(
            "PATCH", f"/api/trips/{trip_id}/members/{member_id}/plan", json=payload
        )
        self.invalidate_tags(f"members:{trip_id}", f"share_info:{trip_id}")
        return res
    def delete_member(self, trip_id: int, member_id: int) -> None:
        self._request("DELETE", f"/api/trips/{trip_id}/members/{member_id}")
        self.invalidate_tags(f"members:{trip_id}", f"share_info:{trip_id}")

    def list_comments(self, trip_id: int) -> list[dict[str, Any]]:
        return self._cached_get(
            f"comments:{trip_id}",
            ("comments", f"comments:{trip_id}"),
            lambda: self._request("GET", f"/api/trips/{trip_id}/comments"),
        )

    def add_comment(
        self, trip_id: int, author_name: str, body: str
    ) -> dict[str, Any]:
        res = self._request(
            "POST",
            f"/api/trips/{trip_id}/comments",
            json={"author_name": author_name, "body": body},
        )
        self.invalidate_tags(f"comments:{trip_id}")
        return res

    def delete_comment(self, trip_id: int, comment_id: int) -> None:
        self._request("DELETE", f"/api/trips/{trip_id}/comments/{comment_id}")
        self.invalidate_tags(f"comments:{trip_id}")
