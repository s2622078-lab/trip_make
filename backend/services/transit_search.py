"""Multi-modal transit route builder (飛行機 / 新幹線 / 電車 / 路線バス) with sorting & priority."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from urllib.parse import quote, quote_plus

import httpx

from backend.config import get_mapbox_key
from backend.services.recommendations import haversine_km, resolve_prefecture

ALL_TRANSIT_MODES = ("飛行機", "新幹線", "電車", "路線バス")


def _round_100(val: float) -> int:
    return max(300, int(round(val / 100.0) * 100))


def _format_duration_ja(minutes: int) -> str:
    hrs, mins = divmod(max(1, int(minutes)), 60)
    if hrs == 0:
        return f"約{mins}分"
    if mins == 0:
        return f"約{hrs}時間"
    return f"約{hrs}時間{mins}分"


def _mapbox_distance_and_duration(
    origin: str, destination: str, token: str
) -> tuple[float, int] | None:
    """Resolve origin/destination via Mapbox Geocoding + Directions (returns km, driving minutes)."""
    if not token or not origin.strip() or not destination.strip():
        return None
    try:
        with httpx.Client(timeout=8.0) as client:
            coords: list[tuple[float, float]] = []
            for place in (origin.strip(), destination.strip()):
                g_url = f"https://api.mapbox.com/geocoding/v5/mapbox.places/{quote(place)}.json"
                g_resp = client.get(
                    g_url,
                    params={"access_token": token, "language": "ja", "country": "jp", "limit": 1},
                )
                if g_resp.status_code >= 400:
                    return None
                feats = g_resp.json().get("features") or []
                if not feats:
                    return None
                lon, lat = feats[0]["center"]
                coords.append((float(lon), float(lat)))

            d_url = (
                f"https://api.mapbox.com/directions/v5/mapbox/driving/"
                f"{coords[0][0]},{coords[0][1]};{coords[1][0]},{coords[1][1]}"
            )
            d_resp = client.get(d_url, params={"access_token": token, "overview": "false"})
            if d_resp.status_code >= 400:
                return None
            routes = d_resp.json().get("routes") or []
            if not routes:
                return None
            dist_km = round(float(routes[0]["distance"]) / 1000.0, 1)
            dur_min = max(10, int(round(float(routes[0]["duration"]) / 60.0)))
            return max(dist_km, 5.0), dur_min
    except Exception:
        return None


def _estimate_distance_km(
    origin: str, destination: str
) -> tuple[float, bool, bool, int | None]:
    """Return (distance_km, involves_okinawa, involves_hokkaido, mapbox_driving_minutes)."""
    orig_pref = resolve_prefecture(origin)
    dest_pref = resolve_prefecture(destination)
    orig_code = orig_pref["code"] if orig_pref else None
    dest_code = dest_pref["code"] if dest_pref else None

    involves_okinawa = ("JP-47" in (orig_code, dest_code)) and (orig_code != dest_code)
    involves_hokkaido = ("JP-01" in (orig_code, dest_code)) and (orig_code != dest_code)

    mapbox_token = get_mapbox_key()
    if mapbox_token and not involves_okinawa:
        mb = _mapbox_distance_and_duration(origin, destination, mapbox_token)
        if mb is not None:
            return mb[0], involves_okinawa, involves_hokkaido, mb[1]

    if orig_pref and dest_pref:
        dist = haversine_km(
            orig_pref["lat"], orig_pref["lon"], dest_pref["lat"], dest_pref["lon"]
        )
        if dist < 5.0:
            dist = 25.0
        return dist, involves_okinawa, involves_hokkaido, None
    return 350.0, involves_okinawa, involves_hokkaido, None


def build_transit_routes(
    *,
    origin: str,
    destination: str,
    outbound_date: date,
    return_date: date,
    nights: int,
    adults: int = 1,
    selected_modes: list[str] | None = None,
    flight_result: dict[str, Any] | None = None,
    sort_by: str = "cheapest",
    preferred_mode: str | None = None,
    max_price: int | None = None,
) -> list[dict[str, Any]]:
    """Build and rank optimal transit routes across 飛行機 / 新幹線 / 電車 / 路線バス."""
    orig_lbl = (origin or "").strip() or "出発地"
    dest_lbl = (destination or "").strip() or "目的地"
    modes = [m for m in (selected_modes or list(ALL_TRANSIT_MODES)) if m in ALL_TRANSIT_MODES]
    if not modes:
        modes = list(ALL_TRANSIT_MODES)

    dist_km, involves_okinawa, involves_hokkaido, mapbox_drive_mins = _estimate_distance_km(
        orig_lbl, dest_lbl
    )
    routes: list[dict[str, Any]] = []

    yahoo_url = (
        f"https://transit.yahoo.co.jp/search/result?from={quote_plus(orig_lbl)}&to={quote_plus(dest_lbl)}"
        f"&y={outbound_date.year}&m={outbound_date.month:02d}&d={outbound_date.day:02d}"
    )

    # 1. 飛行機
    if "飛行機" in modes:
        ch = (flight_result or {}).get("cheapest")
        # Include ~120 min for airport access, check-in, security, and baggage claim
        flight_mins = max(135, int(dist_km / 750.0 * 60.0 + 120))
        if ch:
            cost = int(ch["lowest_price"])
            dep_code = (flight_result or {}).get("departure_id") or orig_lbl
            arr_code = (flight_result or {}).get("arrival_id") or dest_lbl
            al = f"（{ch['airline']}）" if ch.get("airline") else ""
            routes.append(
                {
                    "mode": "飛行機",
                    "booking_type": "飛行機",
                    "route_summary": f"{dep_code}空港 →（空路{al}）→ {arr_code}空港",
                    "outbound_date": ch["outbound_date"],
                    "return_date": ch["return_date"],
                    "nights": int(ch["nights"]),
                    "duration_minutes": flight_mins,
                    "duration_label": f"片道 {_format_duration_ja(flight_mins)}",
                    "estimated_cost": cost,
                    "is_live_price": True,
                    "url": ch["google_flights_url"],
                    "note": "SerpApi Google Flights 実検索の最安運賃（空港アクセス・手続き時間込み目安）",
                    "priority_rank": 0,
                }
            )
        else:
            est_flight = _round_100((11000 + dist_km * 8.5) * 2) * adults
            q_gf = quote_plus(
                f"{orig_lbl}から{dest_lbl}への航空券 {outbound_date.isoformat()}から{return_date.isoformat()}"
            )
            routes.append(
                {
                    "mode": "飛行機",
                    "booking_type": "飛行機",
                    "route_summary": f"{orig_lbl}最寄り空港 →（空路）→ {dest_lbl}最寄り空港",
                    "outbound_date": outbound_date.isoformat(),
                    "return_date": return_date.isoformat(),
                    "nights": nights,
                    "duration_minutes": flight_mins,
                    "duration_label": f"片道 {_format_duration_ja(flight_mins)}",
                    "estimated_cost": est_flight,
                    "is_live_price": False,
                    "url": f"https://www.google.com/travel/flights?q={q_gf}&hl=ja",
                    "note": "距離ベースの往復概算目安（Google Flightsで確認可能）",
                    "priority_rank": 0,
                }
            )

    # 2. 新幹線 (excluded for Okinawa island crossings)
    if "新幹線" in modes and not involves_okinawa:
        shinkansen_mins = max(45, int(dist_km / 210.0 * 60.0 + 25))
        shinkansen_cost = _round_100(max(6000.0, (3200.0 + dist_km * 34.0) * 2)) * adults
        routes.append(
            {
                "mode": "新幹線",
                "booking_type": "新幹線",
                "route_summary": f"{orig_lbl}駅 →（新幹線）→ {dest_lbl}駅",
                "outbound_date": outbound_date.isoformat(),
                "return_date": return_date.isoformat(),
                "nights": nights,
                "duration_minutes": shinkansen_mins,
                "duration_label": f"片道 {_format_duration_ja(shinkansen_mins)}",
                "estimated_cost": shinkansen_cost,
                "is_live_price": False,
                "url": "https://www.eki-net.com/Personal/Top/Index",
                "note": "定時性が高く市街地駅へ直結（えきねっと・スマートEX早割でさらに割引可）",
                "priority_rank": 0,
            }
        )

    # 3. 電車（在来線・特急）
    if "電車" in modes and not involves_okinawa and not involves_hokkaido:
        train_mins = max(20, int(dist_km / 65.0 * 60.0 + 15))
        train_cost = _round_100(max(1200.0, (800.0 + dist_km * 18.0) * 2)) * adults
        routes.append(
            {
                "mode": "電車",
                "booking_type": "その他",
                "route_summary": f"{orig_lbl} →（JR在来線・特急/私鉄）→ {dest_lbl}",
                "outbound_date": outbound_date.isoformat(),
                "return_date": return_date.isoformat(),
                "nights": nights,
                "duration_minutes": train_mins,
                "duration_label": f"片道 {_format_duration_ja(train_mins)}",
                "estimated_cost": train_cost,
                "is_live_price": False,
                "url": yahoo_url,
                "note": "乗換柔軟で途中下車しやすい（青春18きっぷ・特急トクだ値も利用可）",
                "priority_rank": 0,
            }
        )

    # 4. 路線バス（高速・路線バス）
    if "路線バス" in modes and not involves_okinawa and not involves_hokkaido:
        bus_mins = (
            max(20, int(round(mapbox_drive_mins * 1.15)))
            if mapbox_drive_mins is not None
            else max(25, int(dist_km / 52.0 * 60.0 + 20))
        )
        bus_cost = _round_100(max(1000.0, (700.0 + dist_km * 11.0) * 2)) * adults
        routes.append(
            {
                "mode": "路線バス",
                "booking_type": "その他",
                "route_summary": f"{orig_lbl}バス停 →（路線バス・高速バス）→ {dest_lbl}",
                "outbound_date": outbound_date.isoformat(),
                "return_date": return_date.isoformat(),
                "nights": nights,
                "duration_minutes": bus_mins,
                "duration_label": f"片道 {_format_duration_ja(bus_mins)}",
                "estimated_cost": bus_cost,
                "is_live_price": False,
                "url": yahoo_url if dist_km < 120 else "https://www.kosokubus.com/",
                "note": "交通費を最安に抑えやすい移動手段（夜行便で宿代節約も可）",
                "priority_rank": 0,
            }
        )

    if max_price and max_price > 0:
        filtered = [r for r in routes if r["estimated_cost"] <= max_price]
        if filtered:
            routes = filtered

    pref = preferred_mode if preferred_mode in ALL_TRANSIT_MODES else None
    if sort_by == "fastest":
        routes.sort(
            key=lambda r: (
                r["duration_minutes"],
                0 if (pref and r["mode"] == pref) else 1,
                r["estimated_cost"],
            )
        )
    elif sort_by == "priority" and pref:
        routes.sort(
            key=lambda r: (
                0 if r["mode"] == pref else 1,
                r["estimated_cost"],
                r["duration_minutes"],
            )
        )
    else:
        routes.sort(
            key=lambda r: (
                r["estimated_cost"],
                0 if (pref and r["mode"] == pref) else 1,
                r["duration_minutes"],
            )
        )

    for idx, r in enumerate(routes, start=1):
        r["priority_rank"] = idx
    return routes
