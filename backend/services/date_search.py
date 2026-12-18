"""Flexible date pattern generation, search URL building, and price ranking."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from urllib.parse import quote_plus


def generate_date_patterns(
    start_window: date,
    end_window: date,
    nights: int,
    must_include_date: date | None = None,
) -> list[tuple[date, date]]:
    """Generate all valid (start_date, end_date) pairs within the window.

    Every generated trip spans `nights` nights (`end_date = start_date + timedelta(days=nights)`),
    stays inside `[start_window, end_window]`, and includes `must_include_date` if provided.
    """
    if nights < 1 or end_window < start_window:
        return []

    patterns: list[tuple[date, date]] = []
    current = start_window
    delta = timedelta(days=nights)

    while current + delta <= end_window:
        end_d = current + delta
        if must_include_date is None or (current <= must_include_date <= end_d):
            patterns.append((current, end_d))
        current += timedelta(days=1)

    return patterns


def build_search_urls(
    origin: str,
    destination: str,
    start_date: date,
    end_date: date,
) -> dict[str, str]:
    """Build direct search URLs with pre-filled dates and route/destination parameters."""
    nights = max(1, (end_date - start_date).days)
    dest_clean = destination.strip() or "東京"
    origin_clean = origin.strip() or "東京"

    flights_query = f"Flights from {origin_clean} to {dest_clean} on {start_date.isoformat()} through {end_date.isoformat()}"
    google_flights = f"https://www.google.com/travel/flights?q={quote_plus(flights_query)}&hl=ja"

    skyscanner_q = f"{origin_clean} {dest_clean}"
    skyscanner = (
        f"https://www.skyscanner.jp/transport/flights/"
        f"?oym={start_date.strftime('%y%m')}&iym={end_date.strftime('%y%m')}"
        f"&selectedoday={start_date.strftime('%d')}&selectediday={end_date.strftime('%d')}"
        f"&q={quote_plus(skyscanner_q)}"
    )

    rakuten_travel = (
        "https://kw.travel.rakuten.co.jp/keyword/Search.do"
        f"?f_query={quote_plus(dest_clean, encoding='cp932', errors='ignore')}"
        f"&f_nen1={start_date.year}&f_tuki1={start_date.month}&f_hi1={start_date.day}"
        f"&f_nen2={end_date.year}&f_tuki2={end_date.month}&f_hi2={end_date.day}"
        "&f_otona_su=1&f_heya_su=1"
    )

    jalan = (
        "https://www.jalan.net/uw/uwp2011/uww2011init.do"
        f"?keyword={quote_plus(dest_clean)}"
        f"&stayYear={start_date.year}&stayMonth={start_date.month}&stayDay={start_date.day}"
        f"&stayCount={nights}"
    )

    google_hotels_query = f"{dest_clean} ホテル"
    google_hotels = (
        "https://www.google.com/travel/hotels"
        f"?q={quote_plus(google_hotels_query)}"
        f"&checkin={start_date.isoformat()}&checkout={end_date.isoformat()}&hl=ja"
    )

    return {
        "google_flights": google_flights,
        "skyscanner": skyscanner,
        "rakuten_travel": rakuten_travel,
        "jalan": jalan,
        "google_hotels": google_hotels,
    }


def merge_and_rank_patterns(
    patterns: list[tuple[date, date]],
    candidates_by_pair: dict[tuple[str, str], dict[str, Any]],
    origin: str,
    destination: str,
    confirmed_start_date: str | None,
) -> list[dict[str, Any]]:
    """Combine generated date patterns with recorded real prices and sort cheapest-first."""
    items: list[dict[str, Any]] = []

    for start_d, end_d in patterns:
        s_iso = start_d.isoformat()
        e_iso = end_d.isoformat()
        cand = candidates_by_pair.get((s_iso, e_iso))

        transport_cost = cand["transport_cost"] if cand else None
        lodging_cost = cand["lodging_cost"] if cand else None
        memo = cand["memo"] if cand else ""

        has_price = transport_cost is not None or lodging_cost is not None
        total_cost = (
            (transport_cost or 0) + (lodging_cost or 0) if has_price else None
        )

        items.append(
            {
                "start_date": s_iso,
                "end_date": e_iso,
                "nights": (end_d - start_d).days,
                "transport_cost": transport_cost,
                "lodging_cost": lodging_cost,
                "total_cost": total_cost,
                "has_price": has_price,
                "memo": memo,
                "is_confirmed": confirmed_start_date == s_iso,
                "search_urls": build_search_urls(origin, destination, start_d, end_d),
            }
        )

    # Recorded prices come first ordered by ascending total_cost, then unpriced patterns chronologically.
    items.sort(
        key=lambda row: (
            0 if row["has_price"] else 1,
            row["total_cost"] if row["total_cost"] is not None else 10**12,
            row["start_date"],
        )
    )
    return items
