"""Trip CRUD, Share ID lookup, date pattern exploration, candidate pricing, and budget summary."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.repository import get_repository
from backend.routers.auth import get_optional_current_user
from backend.schemas import (
    BudgetSummaryResponse,
    DateCandidateResponse,
    DateCandidateUpsert,
    DatePatternResponse,
    DaySummary,
    FlightSearchRequest,
    FlightSearchResponse,
    TripCreate,
    TripRecommendationResponse,
    TripResponse,
    TripUpdate,
)
from backend.services.date_search import generate_date_patterns, merge_and_rank_patterns
from backend.services.flight_search import (
    build_google_flights_url,
    search_flights_serpapi,
    search_hotels_serpapi,
)
from backend.services.recommendations import build_trip_recommendations
from backend.services.transit_search import build_transit_routes

router = APIRouter(prefix="/api/trips", tags=["trips"])


def _get_trip_or_404(repo, trip_id: int) -> dict:
    trip = repo.get_trip(trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    return trip


@router.get("", response_model=list[TripResponse])
def list_trips(
    share_ids: Optional[str] = Query(default=None),
    current_user: Optional[dict[str, Any]] = Depends(get_optional_current_user),
):
    repo = get_repository()
    if current_user is not None:
        extra_codes = (
            [s.strip().upper() for s in share_ids.split(",") if s.strip()]
            if share_ids is not None
            else []
        )
        if extra_codes:
            saved_codes = repo.add_user_share_codes(current_user["id"], extra_codes)
        else:
            saved_codes = repo.list_user_share_codes(current_user["id"])
        return repo.list_trips(share_ids=saved_codes)
    if share_ids is not None:
        parsed = [s.strip() for s in share_ids.split(",") if s.strip()]
        return repo.list_trips(share_ids=parsed)
    return repo.list_trips()


@router.get("/by-share/{share_id}", response_model=TripResponse)
def get_trip_by_share_id(
    share_id: str,
    current_user: Optional[dict[str, Any]] = Depends(get_optional_current_user),
):
    repo = get_repository()
    trip = repo.get_trip_by_share_id(share_id)
    if not trip:
        raise HTTPException(
            status_code=404,
            detail="指定された計画ID（共有ID）の旅行計画が見つかりませんでした。",
        )
    if current_user is not None:
        code = (trip.get("share_code") or trip.get("share_id") or "").strip().upper()
        if code:
            repo.add_user_share_codes(current_user["id"], [code])
    return trip


@router.post("", response_model=TripResponse, status_code=status.HTTP_201_CREATED)
def create_trip(
    payload: TripCreate,
    current_user: Optional[dict[str, Any]] = Depends(get_optional_current_user),
):
    repo = get_repository()
    organizer_name = (
        (current_user.get("display_name") or "").strip()
        if current_user is not None
        else "自分"
    ) or "自分"
    created = repo.create_trip(
        {
            "title": payload.title.strip(),
            "origin": payload.origin.strip(),
            "destination": payload.destination.strip(),
            "start_window": payload.start_window.isoformat(),
            "end_window": payload.end_window.isoformat(),
            "nights": payload.nights,
            "must_include_date": (
                payload.must_include_date.isoformat()
                if payload.must_include_date
                else None
            ),
            "confirmed_start_date": (
                payload.confirmed_start_date.isoformat()
                if payload.confirmed_start_date
                else None
            ),
            "budget": payload.budget,
            "status": payload.status,
            "organizer_name": organizer_name,
        }
    )
    if current_user is not None:
        code = (created.get("share_code") or created.get("share_id") or "").strip().upper()
        if code:
            repo.add_user_share_codes(current_user["id"], [code])
    return created


@router.get("/{trip_id}", response_model=TripResponse)
def get_trip(trip_id: int):
    repo = get_repository()
    return _get_trip_or_404(repo, trip_id)


@router.patch("/{trip_id}", response_model=TripResponse)
def update_trip(trip_id: int, payload: TripUpdate):
    repo = get_repository()
    existing = _get_trip_or_404(repo, trip_id)

    start_w = (
        payload.start_window.isoformat()
        if payload.start_window is not None
        else existing["start_window"]
    )
    end_w = (
        payload.end_window.isoformat()
        if payload.end_window is not None
        else existing["end_window"]
    )
    if date.fromisoformat(end_w) < date.fromisoformat(start_w):
        raise HTTPException(
            status_code=422, detail="end_window must be on or after start_window"
        )

    if payload.clear_must_include_date:
        must_date = None
    elif payload.must_include_date is not None:
        must_date = payload.must_include_date.isoformat()
    else:
        must_date = existing["must_include_date"]

    if must_date is not None:
        if not (
            date.fromisoformat(start_w)
            <= date.fromisoformat(must_date)
            <= date.fromisoformat(end_w)
        ):
            raise HTTPException(
                status_code=422,
                detail="must_include_date must fall within start_window and end_window",
            )

    if payload.clear_confirmed_start_date:
        confirmed_start = None
    elif payload.confirmed_start_date is not None:
        confirmed_start = payload.confirmed_start_date.isoformat()
    else:
        confirmed_start = existing["confirmed_start_date"]

    if payload.clear_header_photo:
        header_photo_id = None
    elif payload.header_photo_id is not None:
        ph = repo.get_photo(payload.header_photo_id)
        if not ph or int(ph["trip_id"]) != trip_id:
            raise HTTPException(
                status_code=404, detail="指定された写真がこの旅行に見つかりません。"
            )
        header_photo_id = payload.header_photo_id
    else:
        header_photo_id = existing.get("header_photo_id")

    return repo.update_trip(
        trip_id,
        {
            "title": payload.title.strip() if payload.title is not None else existing["title"],
            "origin": payload.origin.strip() if payload.origin is not None else existing["origin"],
            "destination": (
                payload.destination.strip()
                if payload.destination is not None
                else existing["destination"]
            ),
            "start_window": start_w,
            "end_window": end_w,
            "nights": payload.nights if payload.nights is not None else existing["nights"],
            "must_include_date": must_date,
            "confirmed_start_date": confirmed_start,
            "budget": payload.budget if payload.budget is not None else existing["budget"],
            "status": (
                payload.status
                if payload.status is not None
                else existing.get("status", "計画中")
            ),
            "header_photo_id": header_photo_id,
            "estimated_flight_price": (
                payload.estimated_flight_price
                if payload.estimated_flight_price is not None
                else existing.get("estimated_flight_price")
            ),
        },
    )


@router.delete("/{trip_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_trip(trip_id: int):
    repo = get_repository()
    _get_trip_or_404(repo, trip_id)
    repo.delete_trip(trip_id)


@router.get("/{trip_id}/date-patterns", response_model=list[DatePatternResponse])
def get_date_patterns(trip_id: int):
    repo = get_repository()
    trip = _get_trip_or_404(repo, trip_id)
    patterns = generate_date_patterns(
        start_window=date.fromisoformat(trip["start_window"]),
        end_window=date.fromisoformat(trip["end_window"]),
        nights=trip["nights"],
        must_include_date=(
            date.fromisoformat(trip["must_include_date"])
            if trip["must_include_date"]
            else None
        ),
    )
    rows = repo.list_date_candidates(trip_id)
    candidates_by_pair = {(r["start_date"], r["end_date"]): r for r in rows}
    return merge_and_rank_patterns(
        patterns=patterns,
        candidates_by_pair=candidates_by_pair,
        origin=trip["origin"],
        destination=trip["destination"],
        confirmed_start_date=trip["confirmed_start_date"],
    )


@router.put("/{trip_id}/date-candidates", response_model=DateCandidateResponse)
def upsert_date_candidate(trip_id: int, payload: DateCandidateUpsert):
    if payload.end_date <= payload.start_date:
        raise HTTPException(status_code=422, detail="end_date must be after start_date")

    repo = get_repository()
    _get_trip_or_404(repo, trip_id)
    return repo.upsert_date_candidate(
        trip_id,
        {
            "start_date": payload.start_date.isoformat(),
            "end_date": payload.end_date.isoformat(),
            "transport_cost": payload.transport_cost,
            "lodging_cost": payload.lodging_cost,
            "memo": payload.memo.strip(),
        },
    )


@router.get("/{trip_id}/summary", response_model=BudgetSummaryResponse)
def get_trip_summary(trip_id: int):
    repo = get_repository()
    trip = _get_trip_or_404(repo, trip_id)
    total_days = trip["nights"] + 1
    confirmed_start = (
        date.fromisoformat(trip["confirmed_start_date"])
        if trip["confirmed_start_date"]
        else None
    )

    bookings = repo.list_bookings(trip_id)
    wish_items = repo.list_wish_items(trip_id)

    bookings_total = sum(b["cost"] for b in bookings)
    planned_wish_total = sum(
        w["estimated_cost"] for w in wish_items if w["assigned_day"] is not None
    )
    unassigned_wish_total = sum(
        w["estimated_cost"] for w in wish_items if w["assigned_day"] is None
    )
    total_estimated = bookings_total + planned_wish_total
    remaining = trip["budget"] - total_estimated

    days: list[DaySummary] = []
    for day_num in range(1, total_days + 1):
        day_date = (
            (confirmed_start + timedelta(days=day_num - 1)).isoformat()
            if confirmed_start
            else None
        )

        day_bookings_cost = 0
        for b in bookings:
            if b["day_number"] == day_num or (
                b["day_number"] is None and day_date is not None and b["date"] == day_date
            ):
                day_bookings_cost += b["cost"]

        day_wishes = [w for w in wish_items if w["assigned_day"] == day_num]
        day_wish_cost = sum(w["estimated_cost"] for w in day_wishes)
        areas = sorted({w["area"].strip() for w in day_wishes if w["area"].strip()})

        days.append(
            DaySummary(
                day_number=day_num,
                date=day_date,
                bookings_cost=day_bookings_cost,
                wish_cost=day_wish_cost,
                subtotal=day_bookings_cost + day_wish_cost,
                areas=areas,
                area_warning=len(areas) >= 3,
            )
        )

    return BudgetSummaryResponse(
        trip_id=trip_id,
        budget=trip["budget"],
        bookings_total=bookings_total,
        planned_wish_total=planned_wish_total,
        unassigned_wish_total=unassigned_wish_total,
        total_estimated=total_estimated,
        remaining=remaining,
        days=days,
    )


@router.get("/{trip_id}/recommendations", response_model=TripRecommendationResponse)
def get_trip_recommendations(trip_id: int):
    repo = get_repository()
    trip = _get_trip_or_404(repo, trip_id)
    date_candidates = repo.list_date_candidates(trip_id)
    wish_items = repo.list_wish_items(trip_id)
    bookings = repo.list_bookings(trip_id)
    return build_trip_recommendations(
        trip=trip,
        date_candidates=date_candidates,
        wish_items=wish_items,
        bookings=bookings,
    )


@router.post("/{trip_id}/flight-search", response_model=FlightSearchResponse)
def run_trip_flight_search(trip_id: int, payload: FlightSearchRequest):
    repo = get_repository()
    trip = _get_trip_or_404(repo, trip_id)

    from datetime import datetime, timezone

    if not payload.search_flights and not payload.search_hotels:
        raise HTTPException(
            status_code=422,
            detail="移動方法または宿の少なくとも一方を検索対象にしてください。",
        )

    existing_saved = trip.get("flight_search_results")
    if not isinstance(existing_saved, dict):
        existing_saved = {}

    run_flight_api = payload.search_flights and ("飛行機" in payload.transport_modes)
    now_iso = datetime.now(timezone.utc).astimezone().isoformat(timespec="minutes")

    try:
        if run_flight_api:
            result = search_flights_serpapi(
                departure_id=payload.departure_id,
                arrival_id=payload.arrival_id,
                start_date=payload.start_date,
                end_date=payload.end_date,
                nights=payload.nights,
                adults=payload.adults,
                flexible_nights=payload.flexible_nights,
                max_candidates=payload.max_candidates,
                nonstop_only=payload.nonstop_only,
                stops=payload.stops,
                carry_on_bags=payload.carry_on_bags,
                travel_class=payload.travel_class,
                max_price=payload.flight_max_price,
                force_refresh=payload.force_refresh,
            )
        elif not payload.search_flights and existing_saved.get("candidates"):
            # Preserve previously searched flight results when searching hotels only
            result = dict(existing_saved)
            result["error"] = None
        else:
            fallback_ret = min(
                payload.end_date,
                payload.start_date + timedelta(days=max(1, payload.nights)),
            )
            result = {
                "departure_id": payload.departure_id.strip().upper(),
                "arrival_id": payload.arrival_id.strip().upper(),
                "adults": payload.adults,
                "total_patterns": 0,
                "compared_patterns": 0,
                "candidates": [],
                "cheapest": None,
                "searched_at": now_iso if payload.search_flights else "",
                "fallback_url": build_google_flights_url(
                    payload.departure_id,
                    payload.arrival_id,
                    payload.start_date,
                    fallback_ret,
                    payload.adults,
                ),
                "error": None,
            }

        # Multi-modal transit route evaluation (飛行機 / 新幹線 / 電車 / 路線バス)
        eff_transit_origin = (
            payload.transit_origin.strip()
            or (trip.get("origin") or "").strip()
            or payload.departure_id.strip().upper()
        )
        eff_transit_dest = (
            payload.transit_destination.strip()
            or (trip.get("destination") or "").strip()
            or payload.arrival_id.strip().upper()
        )
        result["transit_origin"] = eff_transit_origin
        result["transit_destination"] = eff_transit_dest

        if payload.search_flights:
            ch_fl = result.get("cheapest")
            out_d = (
                date.fromisoformat(ch_fl["outbound_date"])
                if ch_fl
                else payload.start_date
            )
            ret_d = (
                date.fromisoformat(ch_fl["return_date"])
                if ch_fl
                else min(
                    payload.end_date,
                    payload.start_date + timedelta(days=max(1, payload.nights)),
                )
            )
            if ret_d <= out_d:
                ret_d = out_d + timedelta(days=max(1, payload.nights))
            transit_routes = build_transit_routes(
                origin=eff_transit_origin,
                destination=eff_transit_dest,
                outbound_date=out_d,
                return_date=ret_d,
                nights=int(ch_fl["nights"]) if ch_fl else payload.nights,
                adults=payload.adults,
                selected_modes=payload.transport_modes,
                flight_result=result if result.get("candidates") else None,
                sort_by=payload.transport_sort_by,
                preferred_mode=payload.preferred_transport,
                max_price=payload.flight_max_price,
            )
            result["transit_routes"] = transit_routes
            result["best_transit_route"] = transit_routes[0] if transit_routes else None
            result["transport_sort_by"] = payload.transport_sort_by
            result["preferred_transport"] = payload.preferred_transport
        else:
            result.setdefault("transit_routes", existing_saved.get("transit_routes") or [])
            result.setdefault("best_transit_route", existing_saved.get("best_transit_route"))
            result["transport_sort_by"] = existing_saved.get(
                "transport_sort_by", payload.transport_sort_by
            )
            result["preferred_transport"] = existing_saved.get(
                "preferred_transport", payload.preferred_transport
            )

        hotel_result = existing_saved.get("hotel_search") if not payload.search_hotels else None
        if payload.search_hotels:
            ch = result.get("cheapest") if payload.search_flights else None
            if ch:
                check_in = date.fromisoformat(ch["outbound_date"])
                check_out = date.fromisoformat(ch["return_date"])
            else:
                check_in = payload.start_date
                check_out = min(
                    payload.end_date,
                    payload.start_date + timedelta(days=max(1, payload.nights)),
                )
                if check_out <= check_in:
                    check_out = check_in + timedelta(days=max(1, payload.nights))
            hotel_q = payload.hotel_query.strip() or (trip.get("destination") or "").strip() or "東京"
            hotel_result = search_hotels_serpapi(
                query=hotel_q,
                check_in_date=check_in,
                check_out_date=check_out,
                adults=payload.adults,
                free_cancellation=payload.hotel_free_cancellation,
                smoke_free=payload.hotel_smoke_free,
                amenities=payload.hotel_amenities,
                max_price=payload.hotel_max_price,
                min_rating=payload.hotel_min_rating,
                hotel_class=payload.hotel_class,
                sort_by=payload.hotel_sort_by,
                force_refresh=payload.force_refresh,
            )
            if not result["searched_at"]:
                result["searched_at"] = hotel_result["searched_at"]
        result["hotel_search"] = hotel_result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    serpapi_flight_failed = (
        run_flight_api and bool(result.get("error")) and not result.get("candidates")
    )
    if serpapi_flight_failed and existing_saved.get("candidates"):
        result["candidates"] = existing_saved["candidates"]
        result["cheapest"] = existing_saved.get("cheapest")

    has_other_transit = any(
        r.get("mode") != "飛行機" for r in (result.get("transit_routes") or [])
    )
    has_any = bool(
        (payload.search_flights and (result.get("candidates") or has_other_transit))
        or (payload.search_hotels and hotel_result and hotel_result.get("properties"))
    )
    if has_any and not (serpapi_flight_failed and not has_other_transit):
        save_ts = (
            (hotel_result or {}).get("searched_at")
            if not payload.search_flights
            else result.get("searched_at")
        ) or result.get("searched_at") or now_iso
        repo.save_flight_search(trip_id, result, save_ts)
    return result
