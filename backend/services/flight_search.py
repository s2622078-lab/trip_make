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


def build_google_hotels_url(
    query: str,
    check_in_date: date,
    check_out_date: date,
    adults: int = 1,
) -> str:
    """Build a manual Google Hotels search URL for verification/fallback."""
    base_q = query.strip() or "東京"
    q = quote(f"{base_q} ホテル {check_in_date.isoformat()}から{check_out_date.isoformat()}")
    return (
        f"https://www.google.com/travel/hotels?hl=ja&gl=jp&curr=JPY&q={q}"
        f"&dates={check_in_date.isoformat()},{check_out_date.isoformat()}&adults={adults}"
    )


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


def _format_flight_clock(raw_time: Any) -> str:
    txt = str(raw_time or "").strip()
    if not txt:
        return ""
    if " " in txt:
        return txt.split(" ")[-1]
    return txt


def _extract_itinerary_summary(itinerary: Any) -> tuple[str, str, str, str]:
    """Return (airline, dep_time, arr_time, departure_token) from a SerpApi flight item."""
    if not isinstance(itinerary, dict):
        return "", "", "", ""
    legs = itinerary.get("flights") or []
    airline = ""
    dep_time = ""
    arr_time = ""
    if legs and isinstance(legs[0], dict):
        airline = str(legs[0].get("airline") or "")
        dep_info = legs[0].get("departure_airport") or {}
        if isinstance(dep_info, dict):
            dep_time = _format_flight_clock(dep_info.get("time"))
    if legs and isinstance(legs[-1], dict):
        arr_info = legs[-1].get("arrival_airport") or {}
        if isinstance(arr_info, dict):
            arr_time = _format_flight_clock(arr_info.get("time"))
    dep_token = str(itinerary.get("departure_token") or "")
    return airline, dep_time, arr_time, dep_token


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

    first_itinerary = best_flights[0] if best_flights else (other_flights[0] if other_flights else None)
    airline, out_dep_t, out_arr_t, dep_token = _extract_itinerary_summary(first_itinerary)

    return {
        "lowest_price": price_int,
        "price_level": insights.get("price_level"),
        "typical_price_range": clean_range,
        "airline": airline,
        "outbound_departure_time": out_dep_t,
        "outbound_arrival_time": out_arr_t,
        "departure_token": dep_token,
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
    nonstop_only: bool = False,
    stops: int | None = None,
    carry_on_bags: bool = False,
    travel_class: int = 1,
    max_price: int | None = None,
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

    effective_stops = 1 if nonstop_only else (stops if stops and stops > 0 else None)
    effective_bags = int(adults) if carry_on_bags else None
    effective_max_price = int(max_price) if max_price and max_price > 0 else None

    cache_key = (
        "flights",
        dep,
        arr,
        start_date.isoformat(),
        end_date.isoformat(),
        int(nights),
        int(adults),
        bool(flexible_nights),
        int(max_candidates),
        effective_stops,
        effective_bags,
        int(travel_class),
        effective_max_price,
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
            "error": "SERPAPI_KEY が未設定です（Streamlit Community Cloud の Secrets または環境変数に設定してください）。",
        }

    candidates: list[dict[str, Any]] = []
    errors: list[str] = []

    with httpx.Client(timeout=15.0, transport=transport) as client:
        for pair in sampled_pairs:
            out_d: date = pair["outbound_date"]
            ret_d: date = pair["return_date"]
            n_nights: int = pair["nights"]
            gf_url = build_google_flights_url(dep, arr, out_d, ret_d, adults)
            params: dict[str, str] = {
                "engine": "google_flights",
                "type": "1",
                "departure_id": dep,
                "arrival_id": arr,
                "outbound_date": out_d.isoformat(),
                "return_date": ret_d.isoformat(),
                "adults": str(adults),
                "travel_class": str(travel_class),
                "currency": "JPY",
                "hl": "ja",
                "gl": "jp",
                "api_key": key,
            }
            if effective_stops is not None:
                params["stops"] = str(effective_stops)
            if effective_bags is not None:
                params["bags"] = str(effective_bags)
            if effective_max_price is not None:
                params["max_price"] = str(effective_max_price)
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
                        "outbound_departure_time": extracted["outbound_departure_time"],
                        "outbound_arrival_time": extracted["outbound_arrival_time"],
                        "return_departure_time": "",
                        "return_arrival_time": "",
                        "google_flights_url": gf_url,
                        "_departure_token": extracted.get("departure_token") or "",
                    }
                )
            except httpx.TimeoutException:
                errors.append(f"{out_d.isoformat()}: タイムアウト(15秒)")
            except Exception as exc:
                errors.append(f"{out_d.isoformat()}: {exc}")

    candidates.sort(key=lambda c: (c["lowest_price"], c["outbound_date"], c["nights"]))
    if candidates and candidates[0].get("_departure_token"):
        cheapest_c = candidates[0]
        ret_params: dict[str, str] = {
            "engine": "google_flights",
            "type": "1",
            "departure_id": dep,
            "arrival_id": arr,
            "outbound_date": cheapest_c["outbound_date"],
            "return_date": cheapest_c["return_date"],
            "adults": str(adults),
            "travel_class": str(travel_class),
            "currency": "JPY",
            "hl": "ja",
            "gl": "jp",
            "departure_token": cheapest_c["_departure_token"],
            "api_key": key,
        }
        try:
            with httpx.Client(timeout=15.0, transport=transport) as ret_client:
                ret_resp = ret_client.get(SERPAPI_ENDPOINT, params=ret_params)
            if ret_resp.status_code < 400:
                ret_data = ret_resp.json()
                if isinstance(ret_data, dict):
                    ret_best = ret_data.get("best_flights") or []
                    ret_other = ret_data.get("other_flights") or []
                    ret_first = ret_best[0] if ret_best else (ret_other[0] if ret_other else None)
                    _, ret_dep_t, ret_arr_t, _ = _extract_itinerary_summary(ret_first)
                    cheapest_c["return_departure_time"] = ret_dep_t
                    cheapest_c["return_arrival_time"] = ret_arr_t
        except Exception:
            pass
    for cand in candidates:
        cand.pop("_departure_token", None)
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


def search_hotels_serpapi(
    *,
    query: str,
    check_in_date: date,
    check_out_date: date,
    adults: int = 1,
    free_cancellation: bool = False,
    smoke_free: bool = False,
    amenities: list[int] | None = None,
    max_price: int | None = None,
    min_rating: int | None = None,
    hotel_class: str | None = None,
    sort_by: int = 3,
    force_refresh: bool = False,
    api_key: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Query SerpApi Google Hotels with conditional filters and 6-hour caching."""
    q = query.strip()
    if not q:
        raise ValueError("宿泊エリア・目的地を入力してください。")
    if check_out_date <= check_in_date:
        raise ValueError("チェックアウト日はチェックイン日より後にしてください。")

    clean_amenities = sorted({int(a) for a in (amenities or [])})
    effective_max_price = int(max_price) if max_price and max_price > 0 else None
    effective_class = (hotel_class or "").strip() or None
    fallback_url = build_google_hotels_url(q, check_in_date, check_out_date, adults)

    cache_key = (
        "hotels",
        q,
        check_in_date.isoformat(),
        check_out_date.isoformat(),
        int(adults),
        bool(free_cancellation),
        bool(smoke_free),
        tuple(clean_amenities),
        effective_max_price,
        min_rating,
        effective_class,
        int(sort_by),
    )
    if not force_refresh and transport is None:
        with _CACHE_LOCK:
            hit = _FLIGHT_CACHE.get(cache_key)
            if hit is not None and (time.monotonic() - hit[0]) < CACHE_TTL_SECONDS:
                return dict(hit[1])

    searched_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="minutes")
    key = (api_key if api_key is not None else get_serpapi_key()).strip()
    if not key:
        return {
            "query": q,
            "check_in_date": check_in_date.isoformat(),
            "check_out_date": check_out_date.isoformat(),
            "adults": adults,
            "properties": [],
            "cheapest": None,
            "searched_at": searched_at,
            "fallback_url": fallback_url,
            "error": "SERPAPI_KEY が未設定です（Streamlit Community Cloud の Secrets または環境変数に設定してください）。",
        }

    params: dict[str, str] = {
        "engine": "google_hotels",
        "q": q,
        "check_in_date": check_in_date.isoformat(),
        "check_out_date": check_out_date.isoformat(),
        "adults": str(adults),
        "currency": "JPY",
        "hl": "ja",
        "gl": "jp",
        "sort_by": str(sort_by),
        "api_key": key,
    }
    if free_cancellation:
        params["free_cancellation"] = "true"
    if clean_amenities:
        params["amenities"] = ",".join(str(a) for a in clean_amenities)
    if effective_max_price is not None:
        params["max_price"] = str(effective_max_price)
    if min_rating is not None:
        params["rating"] = str(min_rating)
    if effective_class:
        params["hotel_class"] = effective_class

    properties: list[dict[str, Any]] = []
    err_msg: str | None = None
    try:
        with httpx.Client(timeout=15.0, transport=transport) as client:
            resp = client.get(SERPAPI_ENDPOINT, params=params)
        if resp.status_code >= 400:
            err_msg = f"HTTP {resp.status_code}"
        else:
            data = resp.json()
            if isinstance(data, dict) and data.get("error"):
                err_msg = str(data["error"])
            else:
                raw_props = (data.get("properties") or []) if isinstance(data, dict) else []
                for p in raw_props:
                    if not isinstance(p, dict) or not p.get("name"):
                        continue
                    raw_amenities = [str(a) for a in (p.get("amenities") or [])]
                    if smoke_free:
                        joined_txt = " ".join(
                            [str(p.get("name") or ""), str(p.get("description") or ""), *raw_amenities]
                        ).lower()
                        if not any(
                            kw in joined_txt
                            for kw in ("smoke-free", "smoke free", "non-smoking", "nonsmoking", "禁煙")
                        ):
                            continue
                    rpn = p.get("rate_per_night") or {}
                    tot = p.get("total_rate") or {}
                    per_night = _parse_price_int(
                        rpn.get("extracted_lowest") or rpn.get("lowest")
                    )
                    total_rate = _parse_price_int(
                        tot.get("extracted_lowest") or tot.get("lowest")
                    )
                    raw_class = p.get("extracted_hotel_class") or p.get("hotel_class")
                    try:
                        cls_int = int(raw_class) if raw_class is not None else None
                    except (TypeError, ValueError):
                        cls_int = None
                    raw_rating = p.get("overall_rating")
                    try:
                        rating_f = float(raw_rating) if raw_rating is not None else None
                    except (TypeError, ValueError):
                        rating_f = None
                    properties.append(
                        {
                            "name": str(p["name"]),
                            "rate_per_night": per_night,
                            "total_rate": total_rate,
                            "overall_rating": rating_f,
                            "reviews": p.get("reviews"),
                            "hotel_class": cls_int,
                            "free_cancellation": bool(p.get("free_cancellation")),
                            "amenities": raw_amenities[:6],
                            "link": str(p.get("link") or fallback_url),
                        }
                    )
                    if len(properties) >= 8:
                        break
                if not properties:
                    err_msg = "条件に合う宿が見つかりませんでした。"
    except httpx.TimeoutException:
        err_msg = "宿検索がタイムアウト(15秒)しました。"
    except Exception as exc:
        err_msg = f"宿検索エラー: {exc}"

    cheapest_prop = None
    priced = [
        pr
        for pr in properties
        if (pr["total_rate"] is not None or pr["rate_per_night"] is not None)
    ]
    if priced:
        cheapest_prop = min(
            priced,
            key=lambda pr: pr["total_rate"]
            if pr["total_rate"] is not None
            else pr["rate_per_night"],
        )
    elif properties:
        cheapest_prop = properties[0]

    result = {
        "query": q,
        "check_in_date": check_in_date.isoformat(),
        "check_out_date": check_out_date.isoformat(),
        "adults": adults,
        "properties": properties,
        "cheapest": cheapest_prop,
        "searched_at": searched_at,
        "fallback_url": fallback_url,
        "error": err_msg if not properties else None,
    }
    if properties and transport is None:
        with _CACHE_LOCK:
            _FLIGHT_CACHE[cache_key] = (time.monotonic(), dict(result))
    return result
