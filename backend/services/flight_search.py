"""SerpApi Google Flights search service with candidate sampling, caching, and fallback."""

from __future__ import annotations

import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import httpx

from backend.config import get_serpapi_key

SERPAPI_ENDPOINT = "https://serpapi.com/search.json"
CACHE_TTL_SECONDS = 21600  # 6 hours

_CACHE_LOCK = threading.Lock()
_FLIGHT_CACHE: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}


def clear_flight_cache() -> None:
    """Clear in-memory SerpApi response cache (used in tests)."""
    with _CACHE_LOCK:
        _FLIGHT_CACHE.clear()


def build_google_flights_url(
    departure_id: str,
    arrival_id: str,
    outbound_date: date,
    return_date: date,
    adults: int = 1,
) -> str:
    """Build a manual Google Flights search URL for verification/fallback."""
    dep = departure_id.strip().upper()
    arr = arrival_id.strip().upper()
    query = quote(
        f"Flights to {arr} from {dep} on {outbound_date.isoformat()} through {return_date.isoformat()} {adults} adults"
    )
    return f"https://www.google.com/travel/flights?hl=ja&gl=jp&curr=JPY&q={query}"


def generate_flight_date_pairs(
    start_date: date,
    end_date: date,
    nights: int,
    *,
    flexible_nights: bool = False,
    max_candidates: int = 5,
) -> tuple[list[dict[str, Any]], int]:
    """Generate (outbound_date, return_date, nights) pairs and sample down to max_candidates."""
    target_nights = (
        sorted({max(1, nights - 1), nights, nights + 1})
        if flexible_nights
        else [max(1, nights)]
    )
    min_nights = min(target_nights)
    span_days = (end_date - start_date).days
    if end_date < start_date or span_days < min_nights:
        raise ValueError(f"期間を{min_nights}泊以上に設定してください。")

    all_pairs: list[dict[str, Any]] = []
    cur = start_date
    while cur <= end_date:
        for n in target_nights:
            ret = cur + timedelta(days=n)
            if ret <= end_date:
                all_pairs.append(
                    {
                        "outbound_date": cur,
                        "return_date": ret,
                        "nights": n,
                    }
                )
        cur += timedelta(days=1)

    total_count = len(all_pairs)
    limit = max(1, min(7, int(max_candidates)))
    if total_count <= limit:
        return all_pairs, total_count

    if limit == 1:
        return [all_pairs[0]], total_count

    # Evenly sample across the entire window, always including first & last
    indices: list[int] = []
    for i in range(limit):
        idx = round(i * (total_count - 1) / (limit - 1))
        if idx not in indices:
            indices.append(idx)
    while len(indices) < limit:
        for idx in range(total_count):
            if idx not in indices:
                indices.append(idx)
                break
    indices.sort()
    return [all_pairs[i] for i in indices], total_count


def _parse_price_int(val: Any) -> int | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return int(round(float(val)))
    cleaned = re.sub(r"[^\d.]", "", str(val))
    if not cleaned:
        return None
    try:
        return int(round(float(cleaned)))
    except ValueError:
        return None


def _extract_price_and_insights(payload: dict[str, Any]) -> dict[str, Any] | None:
    insights = payload.get("price_insights") or {}
    best_flights = payload.get("best_flights") or []
    other_flights = payload.get("other_flights") or []

    lowest_price = insights.get("lowest_price")
    if lowest_price is None and best_flights:
        lowest_price = best_flights[0].get("price")
    if lowest_price is None and other_flights:
        lowest_price = other_flights[0].get("price")

    price_int = _parse_price_int(lowest_price)
    if price_int is None:
        return None

    typical_range = insights.get("typical_price_range")
    clean_range: list[int] | None = None
    if isinstance(typical_range, (list, tuple)) and len(typical_range) == 2:
        low_r = _parse_price_int(typical_range[0])
        high_r = _parse_price_int(typical_range[1])
        if low_r is not None and high_r is not None:
            clean_range = [low_r, high_r]

    airline = ""
    first_itinerary = best_flights[0] if best_flights else (other_flights[0] if other_flights else None)
    if isinstance(first_itinerary, dict):
        legs = first_itinerary.get("flights") or []
        if legs and isinstance(legs[0], dict):
            airline = str(legs[0].get("airline") or "")

    return {
        "lowest_price": price_int,
        "price_level": insights.get("price_level"),
        "typical_price_range": clean_range,
        "airline": airline,
    }


def search_flights_serpapi(
    *,
    departure_id: str,
    arrival_id: str,
    start_date: date,
    end_date: date,
    nights: int,
    adults: int = 1,
    flexible_nights: bool = False,
    max_candidates: int = 5,
    force_refresh: bool = False,
    api_key: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Query SerpApi Google Flights for sampled date pairs and return sorted cheapest options."""
    dep = departure_id.strip().upper()
    arr = arrival_id.strip().upper()
    if len(dep) != 3 or not dep.isalpha():
        raise ValueError("出発空港は3文字のIATAコード（例: HND）で入力してください。")
    if len(arr) != 3 or not arr.isalpha():
        raise ValueError("到着空港は3文字のIATAコード（例: CTS）で入力してください。")

    sampled_pairs, total_patterns = generate_flight_date_pairs(
        start_date=start_date,
        end_date=end_date,
        nights=nights,
        flexible_nights=flexible_nights,
        max_candidates=max_candidates,
    )

    fallback_ret = min(end_date, start_date + timedelta(days=max(1, nights)))
    fallback_url = build_google_flights_url(dep, arr, start_date, fallback_ret, adults)

    cache_key = (
        dep,
        arr,
        start_date.isoformat(),
        end_date.isoformat(),
        int(nights),
        int(adults),
        bool(flexible_nights),
        int(max_candidates),
    )
    if not force_refresh and transport is None:
        with _CACHE_LOCK:
            hit = _FLIGHT_CACHE.get(cache_key)
            if hit is not None and (time.monotonic() - hit[0]) < CACHE_TTL_SECONDS:
                return dict(hit[1])

    key = (api_key if api_key is not None else get_serpapi_key()).strip()
    if not key:
        return {
            "departure_id": dep,
            "arrival_id": arr,
            "adults": adults,
            "total_patterns": total_patterns,
            "compared_patterns": len(sampled_pairs),
            "candidates": [],
            "cheapest": None,
            "searched_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="minutes"),
            "fallback_url": fallback_url,
            "error": "SERPAPI_KEY が未設定です（.streamlit/secrets.toml または環境変数に設定してください）。",
        }

    candidates: list[dict[str, Any]] = []
    errors: list[str] = []

    with httpx.Client(timeout=15.0, transport=transport) as client:
        for pair in sampled_pairs:
            out_d: date = pair["outbound_date"]
            ret_d: date = pair["return_date"]
            n_nights: int = pair["nights"]
            gf_url = build_google_flights_url(dep, arr, out_d, ret_d, adults)
            params = {
                "engine": "google_flights",
                "type": "1",
                "departure_id": dep,
                "arrival_id": arr,
                "outbound_date": out_d.isoformat(),
                "return_date": ret_d.isoformat(),
                "adults": str(adults),
                "currency": "JPY",
                "hl": "ja",
                "gl": "jp",
                "api_key": key,
            }
            try:
                resp = client.get(SERPAPI_ENDPOINT, params=params)
                if resp.status_code >= 400:
                    errors.append(f"{out_d.isoformat()}: HTTP {resp.status_code}")
                    continue
                data = resp.json()
                if isinstance(data, dict) and data.get("error"):
                    errors.append(f"{out_d.isoformat()}: {data['error']}")
                    continue
                extracted = _extract_price_and_insights(data)
                if extracted is None:
                    errors.append(f"{out_d.isoformat()}: 価格情報なし")
                    continue
                candidates.append(
                    {
                        "outbound_date": out_d.isoformat(),
                        "return_date": ret_d.isoformat(),
                        "nights": n_nights,
                        "lowest_price": extracted["lowest_price"],
                        "price_level": extracted["price_level"],
                        "typical_price_range": extracted["typical_price_range"],
                        "airline": extracted["airline"],
                        "google_flights_url": gf_url,
                    }
                )
            except httpx.TimeoutException:
                errors.append(f"{out_d.isoformat()}: タイムアウト(15秒)")
            except Exception as exc:
                errors.append(f"{out_d.isoformat()}: {exc}")

    candidates.sort(key=lambda c: (c["lowest_price"], c["outbound_date"], c["nights"]))
    searched_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="minutes")

    result = {
        "departure_id": dep,
        "arrival_id": arr,
        "adults": adults,
        "total_patterns": total_patterns,
        "compared_patterns": len(sampled_pairs),
        "candidates": candidates,
        "cheapest": candidates[0] if candidates else None,
        "searched_at": searched_at,
        "fallback_url": fallback_url,
        "error": (
            f"航空券情報を取得できませんでした（{'; '.join(errors[:3])}）。"
            if not candidates
            else None
        ),
    }
    if candidates and transport is None:
        with _CACHE_LOCK:
            _FLIGHT_CACHE[cache_key] = (time.monotonic(), dict(result))
    return result
