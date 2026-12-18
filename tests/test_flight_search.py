"""Tests for SerpApi Google Flights search: sampling cap, flexible nights, persistence, and fallbacks."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend.db import init_db
from backend.main import app
from backend.services.flight_search import (
    clear_flight_cache,
    generate_flight_date_pairs,
    search_flights_serpapi,
    search_hotels_serpapi,
)

APP_PATH = Path(__file__).resolve().parent.parent / "frontend" / "app.py"


def test_sampling_cap_and_flexible_nights() -> None:
    clear_flight_cache()
    start = date.today() + timedelta(days=10)
    end = start + timedelta(days=30)

    # 1 month window with ±1 night flexibility -> sampled down to <= 7
    pairs, total = generate_flight_date_pairs(
        start, end, 3, flexible_nights=True, max_candidates=7
    )
    assert total > 7
    assert len(pairs) == 7
    assert {p["nights"] for p in pairs}.issubset({2, 3, 4})

    # Period shorter than min nights raises ValueError
    with pytest.raises(ValueError, match="泊以上"):
        generate_flight_date_pairs(start, start + timedelta(days=1), 3)

    # Mock SerpApi: 3-night is expensive, 2-night is cheapest, 1 date fails (partial skip)
    called_dates: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        qs = dict(request.url.params)
        out_d = qs["outbound_date"]
        ret_d = qs["return_date"]
        called_dates.append((out_d, ret_d))
        n = (date.fromisoformat(ret_d) - date.fromisoformat(out_d)).days
        if len(called_dates) == 1:
            return httpx.Response(500, json={"error": "upstream error"})
        if n == 2:
            # Fallback to best_flights[0].price when price_insights is absent
            return httpx.Response(
                200,
                json={
                    "best_flights": [
                        {"price": 24800, "flights": [{"airline": "ANA"}]}
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "price_insights": {
                    "lowest_price": 34200,
                    "price_level": "typical",
                    "typical_price_range": [30000, 45000],
                },
                "best_flights": [{"price": 34200, "flights": [{"airline": "JAL"}]}],
            },
        )

    res = search_flights_serpapi(
        departure_id="hnd",
        arrival_id="cts",
        start_date=start,
        end_date=end,
        nights=3,
        adults=1,
        flexible_nights=True,
        max_candidates=7,
        api_key="test-serpapi-key",
        transport=httpx.MockTransport(handler),
    )
    assert len(called_dates) <= 7
    assert res["error"] is None
    assert res["cheapest"]["lowest_price"] == 24800
    assert res["cheapest"]["nights"] == 2
    assert res["candidates"] == sorted(
        res["candidates"], key=lambda c: c["lowest_price"]
    )


def test_flight_search_endpoint_persistence_and_error_preserves_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clear_flight_cache()
    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SERPAPI_KEY", "dummy-key")
    init_db()

    start = date.today() + timedelta(days=20)
    end = start + timedelta(days=5)

    with TestClient(app) as tc:
        trip = tc.post(
            "/api/trips",
            json={
                "title": "札幌航空券テスト",
                "origin": "東京",
                "destination": "札幌",
                "start_window": start.isoformat(),
                "end_window": end.isoformat(),
                "nights": 3,
                "budget": 80000,
            },
        ).json()
        tid = trip["id"]

        # 1. Successful search saves flight_search_results on trip
        monkeypatch.setattr(
            "backend.routers.trips.search_flights_serpapi",
            lambda **kwargs: {
                "departure_id": "HND",
                "arrival_id": "CTS",
                "adults": 1,
                "total_patterns": 3,
                "compared_patterns": 3,
                "candidates": [
                    {
                        "outbound_date": start.isoformat(),
                        "return_date": (start + timedelta(days=3)).isoformat(),
                        "nights": 3,
                        "lowest_price": 29800,
                        "price_level": "low",
                        "typical_price_range": [32000, 48000],
                        "airline": "ANA",
                        "google_flights_url": "https://www.google.com/travel/flights?hl=ja",
                    }
                ],
                "cheapest": {
                    "outbound_date": start.isoformat(),
                    "return_date": (start + timedelta(days=3)).isoformat(),
                    "nights": 3,
                    "lowest_price": 29800,
                    "price_level": "low",
                    "typical_price_range": [32000, 48000],
                    "airline": "ANA",
                    "google_flights_url": "https://www.google.com/travel/flights?hl=ja",
                },
                "searched_at": "2026-12-17T15:30+09:00",
                "fallback_url": "https://www.google.com/travel/flights?hl=ja",
                "error": None,
            },
        )
        r1 = tc.post(
            f"/api/trips/{tid}/flight-search",
            json={
                "departure_id": "HND",
                "arrival_id": "CTS",
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "nights": 3,
                "adults": 1,
                "flexible_nights": False,
                "max_candidates": 5,
            },
        )
        assert r1.status_code == 200
        saved_trip = tc.get(f"/api/trips/{tid}").json()
        assert saved_trip["flight_search_results"]["cheapest"]["lowest_price"] == 29800
        assert saved_trip["flight_searched_at"] == "2026-12-17T15:30+09:00"

        # 2. Failed re-search does NOT overwrite previously saved flight_search_results
        monkeypatch.setattr(
            "backend.routers.trips.search_flights_serpapi",
            lambda **kwargs: {
                "departure_id": "HND",
                "arrival_id": "CTS",
                "adults": 1,
                "total_patterns": 3,
                "compared_patterns": 3,
                "candidates": [],
                "cheapest": None,
                "searched_at": "2026-12-17T16:00+09:00",
                "fallback_url": "https://www.google.com/travel/flights?hl=ja",
                "error": "タイムアウト",
            },
        )
        r2 = tc.post(
            f"/api/trips/{tid}/flight-search",
            json={
                "departure_id": "HND",
                "arrival_id": "CTS",
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "nights": 3,
                "force_refresh": True,
            },
        )
        assert r2.status_code == 200
        assert r2.json()["error"] == "タイムアウト"
        after_fail = tc.get(f"/api/trips/{tid}").json()
        assert after_fail["flight_search_results"]["cheapest"]["lowest_price"] == 29800

        # 3. Reloading Frontend Plan page displays saved results with 0 SerpApi calls & applies to trip
        at = AppTest.from_file(APP_PATH, default_timeout=15)
        at.run()
        at.button(key=f"sidebar_trip_btn_{tid}").click().run()
        at.button(key="home_go_plan_btn").click().run()
        assert not at.exception
        rendered_md = "\n".join(m.value for m in at.markdown)
        assert "¥29,800" in rendered_md
        assert "比較候補一覧" in rendered_md

        at.button(key=f"apply_cheapest_flight_{tid}").click().run()
        assert not at.exception
        applied = tc.get(f"/api/trips/{tid}").json()
        assert applied["confirmed_start_date"] == start.isoformat()
        assert applied["estimated_flight_price"] == 29800
        bookings = tc.get(f"/api/trips/{tid}/bookings").json()
        assert any(b["type"] == "飛行機" and b["cost"] == 29800 for b in bookings)


def test_flight_options_and_conditional_hotel_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clear_flight_cache()
    start = date.today() + timedelta(days=15)
    end = start + timedelta(days=4)

    # 1. Verify flight options are forwarded to SerpApi params
    captured_flight_params: list[dict[str, str]] = []

    def flight_handler(request: httpx.Request) -> httpx.Response:
        captured_flight_params.append(dict(request.url.params))
        return httpx.Response(
            200,
            json={"price_insights": {"lowest_price": 41200, "price_level": "typical"}},
        )

    f_res = search_flights_serpapi(
        departure_id="HND",
        arrival_id="OKA",
        start_date=start,
        end_date=end,
        nights=3,
        adults=2,
        nonstop_only=True,
        carry_on_bags=True,
        travel_class=2,
        max_price=50000,
        api_key="test-key",
        transport=httpx.MockTransport(flight_handler),
    )
    assert f_res["cheapest"]["lowest_price"] == 41200
    assert captured_flight_params[0]["stops"] == "1"
    assert captured_flight_params[0]["bags"] == "2"
    assert captured_flight_params[0]["travel_class"] == "2"
    assert captured_flight_params[0]["max_price"] == "50000"

    # 2. Verify conditional hotel search forwards checkbox & select params
    captured_hotel_params: list[dict[str, str]] = []

    def hotel_handler(request: httpx.Request) -> httpx.Response:
        captured_hotel_params.append(dict(request.url.params))
        return httpx.Response(
            200,
            json={
                "properties": [
                    {
                        "name": "那覇ビジネスホテル",
                        "rate_per_night": {"extracted_lowest": 6500},
                        "total_rate": {"extracted_lowest": 19500},
                        "overall_rating": 4.2,
                        "reviews": 320,
                        "extracted_hotel_class": 3,
                        "free_cancellation": True,
                        "amenities": ["無料Wi-Fi", "朝食無料"],
                        "link": "https://example.com/hotel1",
                    }
                ]
            },
        )

    h_res = search_hotels_serpapi(
        query="沖縄 那覇",
        check_in_date=start,
        check_out_date=start + timedelta(days=3),
        adults=2,
        free_cancellation=True,
        amenities=[35, 9],
        max_price=12000,
        min_rating=8,
        hotel_class="3,4,5",
        sort_by=3,
        api_key="test-key",
        transport=httpx.MockTransport(hotel_handler),
    )
    assert h_res["error"] is None
    assert h_res["cheapest"]["name"] == "那覇ビジネスホテル"
    assert h_res["cheapest"]["total_rate"] == 19500
    hp = captured_hotel_params[0]
    assert hp["engine"] == "google_hotels"
    assert hp["free_cancellation"] == "true"
    assert hp["amenities"] == "9,35"
    assert hp["max_price"] == "12000"
    assert hp["rating"] == "8"
    assert hp["hotel_class"] == "3,4,5"
    assert hp["sort_by"] == "3"

    # 3. Verify combined endpoint saves both flight & hotel results and Plan UI displays & books hotel
    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SERPAPI_KEY", "dummy-key")
    init_db()
    with TestClient(app) as tc:
        trip = tc.post(
            "/api/trips",
            json={
                "title": "沖縄セット検索",
                "origin": "東京",
                "destination": "沖縄",
                "start_window": start.isoformat(),
                "end_window": end.isoformat(),
                "nights": 3,
                "budget": 100000,
            },
        ).json()
        tid = trip["id"]

        monkeypatch.setattr(
            "backend.routers.trips.search_flights_serpapi", lambda **kwargs: f_res
        )
        monkeypatch.setattr(
            "backend.routers.trips.search_hotels_serpapi", lambda **kwargs: h_res
        )
        combined = tc.post(
            f"/api/trips/{tid}/flight-search",
            json={
                "departure_id": "HND",
                "arrival_id": "OKA",
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "nights": 3,
                "adults": 2,
                "search_flights": True,
                "nonstop_only": True,
                "search_hotels": True,
                "hotel_query": "沖縄 那覇",
                "hotel_free_cancellation": True,
                "hotel_amenities": [35, 9],
            },
        )
        assert combined.status_code == 200
        assert combined.json()["hotel_search"]["cheapest"]["name"] == "那覇ビジネスホテル"

        at = AppTest.from_file(APP_PATH, default_timeout=15)
        at.run()
        at.button(key=f"sidebar_trip_btn_{tid}").click().run()
        at.button(key="home_go_plan_btn").click().run()
        assert not at.exception
        rendered_md = "\n".join(m.value for m in at.markdown)
        assert "那覇ビジネスホテル" in rendered_md
        assert "¥41,200" in rendered_md

        at.button(key=f"hs_add_booking_{tid}_1").click().run()
        assert not at.exception
        bookings = tc.get(f"/api/trips/{tid}/bookings").json()
        assert any(
            b["type"] == "宿" and b["title"] == "那覇ビジネスホテル" and b["cost"] == 19500
            for b in bookings
        )


def test_hotel_smoke_free_and_hotel_only_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clear_flight_cache()
    start = date.today() + timedelta(days=12)
    end = start + timedelta(days=3)

    captured_params: list[dict[str, str]] = []

    def hotel_handler(request: httpx.Request) -> httpx.Response:
        captured_params.append(dict(request.url.params))
        return httpx.Response(
            200,
            json={
                "properties": [
                    {
                        "name": "喫煙可ホテル",
                        "rate_per_night": {"extracted_lowest": 5000},
                        "total_rate": {"extracted_lowest": 10000},
                        "amenities": ["Free Wi-Fi", "Pool"],
                        "link": "https://example.com/smoking",
                    },
                    {
                        "name": "全室禁煙リゾート",
                        "rate_per_night": {"extracted_lowest": 8000},
                        "total_rate": {"extracted_lowest": 16000},
                        "overall_rating": 4.6,
                        "extracted_hotel_class": 4,
                        "free_cancellation": True,
                        "amenities": ["Smoke-free property", "Pool", "Air conditioning"],
                        "link": "https://example.com/nonsmoking",
                    },
                ]
            },
        )

    h_res = search_hotels_serpapi(
        query="京都",
        check_in_date=start,
        check_out_date=start + timedelta(days=2),
        adults=1,
        smoke_free=True,
        amenities=[4, 40],
        api_key="test-key",
        transport=httpx.MockTransport(hotel_handler),
    )
    assert h_res["error"] is None
    assert [p["name"] for p in h_res["properties"]] == ["全室禁煙リゾート"]
    assert captured_params[0]["amenities"] == "4,40"

    # Hotel-only search via API must NOT call search_flights_serpapi
    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SERPAPI_KEY", "dummy-key")
    init_db()
    with TestClient(app) as tc:
        trip = tc.post(
            "/api/trips",
            json={
                "title": "京都宿のみテスト",
                "origin": "東京",
                "destination": "京都",
                "start_window": start.isoformat(),
                "end_window": end.isoformat(),
                "nights": 2,
                "budget": 50000,
            },
        ).json()
        tid = trip["id"]

        def _fail_if_called(**kwargs: Any) -> dict[str, Any]:
            raise AssertionError("search_flights_serpapi must not be called in hotel-only mode")

        monkeypatch.setattr("backend.routers.trips.search_flights_serpapi", _fail_if_called)
        monkeypatch.setattr("backend.routers.trips.search_hotels_serpapi", lambda **kwargs: h_res)

        resp = tc.post(
            f"/api/trips/{tid}/flight-search",
            json={
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "nights": 2,
                "adults": 1,
                "search_flights": False,
                "search_hotels": True,
                "hotel_query": "京都",
                "hotel_smoke_free": True,
                "hotel_amenities": [4, 40],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["candidates"] == []
        assert body["hotel_search"]["properties"][0]["name"] == "全室禁煙リゾート"

        at = AppTest.from_file(APP_PATH, default_timeout=15)
        at.run()
        at.button(key=f"sidebar_trip_btn_{tid}").click().run()
        at.button(key="home_go_plan_btn").click().run()
        assert not at.exception
        rendered_md = "\n".join(m.value for m in at.markdown)
        assert "全室禁煙リゾート" in rendered_md
        assert any(c.key == f"hs_smoke_free_{tid}" for c in at.checkbox)
        assert any(b.label == "宿のみ検索" for b in at.button)


def test_multimodal_transit_routes_sorting_and_priority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from backend.services.transit_search import build_transit_routes

    start = date.today() + timedelta(days=10)
    end = start + timedelta(days=3)

    # 1. Price cheapest first: 路線バス is cheapest for 東京 -> 京都
    cheapest_routes = build_transit_routes(
        origin="東京",
        destination="京都",
        outbound_date=start,
        return_date=start + timedelta(days=2),
        nights=2,
        adults=1,
        selected_modes=["飛行機", "新幹線", "電車", "路線バス"],
        sort_by="cheapest",
    )
    assert [r["mode"] for r in cheapest_routes]
    assert cheapest_routes[0]["estimated_cost"] <= cheapest_routes[-1]["estimated_cost"]
    assert cheapest_routes[0]["mode"] == "路線バス"

    # 2. Time fastest first: 新幹線 is fastest for 東京 -> 京都
    fastest_routes = build_transit_routes(
        origin="東京",
        destination="京都",
        outbound_date=start,
        return_date=start + timedelta(days=2),
        nights=2,
        adults=1,
        selected_modes=["飛行機", "新幹線", "電車", "路線バス"],
        sort_by="fastest",
    )
    assert fastest_routes[0]["duration_minutes"] <= fastest_routes[-1]["duration_minutes"]
    assert fastest_routes[0]["mode"] == "新幹線"

    # 3. Priority mode first: 電車 prioritized when preferred_mode="電車"
    priority_routes = build_transit_routes(
        origin="東京",
        destination="京都",
        outbound_date=start,
        return_date=start + timedelta(days=2),
        nights=2,
        adults=1,
        selected_modes=["新幹線", "電車", "路線バス"],
        sort_by="priority",
        preferred_mode="電車",
    )
    assert priority_routes[0]["mode"] == "電車"

    # 4. API & UI integration without calling SerpApi (新幹線/電車/路線バス only)
    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    init_db()
    with TestClient(app) as tc:
        trip = tc.post(
            "/api/trips",
            json={
                "title": "京都移動テスト",
                "origin": "東京",
                "destination": "京都",
                "start_window": start.isoformat(),
                "end_window": end.isoformat(),
                "nights": 2,
                "budget": 60000,
            },
        ).json()
        tid = trip["id"]

        def _fail_if_serpapi(**kwargs: Any) -> dict[str, Any]:
            raise AssertionError("SerpApi must not be called when 飛行機 is unchecked")

        monkeypatch.setattr("backend.routers.trips.search_flights_serpapi", _fail_if_serpapi)
        resp = tc.post(
            f"/api/trips/{tid}/flight-search",
            json={
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "nights": 2,
                "adults": 1,
                "search_flights": True,
                "search_hotels": False,
                "transport_modes": ["新幹線", "電車", "路線バス"],
                "transport_sort_by": "fastest",
                "preferred_transport": "新幹線",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["best_transit_route"]["mode"] == "新幹線"
        assert {r["mode"] for r in data["transit_routes"]} == {"新幹線", "電車", "路線バス"}

        at = AppTest.from_file(APP_PATH, default_timeout=15)
        at.run()
        at.button(key=f"sidebar_trip_btn_{tid}").click().run()
        at.button(key="home_go_plan_btn").click().run()
        assert not at.exception
        rendered_md = "\n".join(m.value for m in at.markdown)
        assert "最適な移動経路" in rendered_md
        assert "移動方法 比較一覧" in rendered_md
        assert any(c.key == f"tm_plane_{tid}" for c in at.checkbox)
        assert any(c.key == f"tm_other_{tid}" for c in at.checkbox)

        # Also verify Flight vs Other side-by-side comparison renders when both are present
        monkeypatch.setattr(
            "backend.routers.trips.search_flights_serpapi",
            lambda **kwargs: {
                "departure_id": kwargs["departure_id"],
                "arrival_id": kwargs["arrival_id"],
                "adults": 1,
                "total_patterns": 1,
                "compared_patterns": 1,
                "candidates": [
                    {
                        "outbound_date": start.isoformat(),
                        "return_date": (start + timedelta(days=2)).isoformat(),
                        "nights": 2,
                        "lowest_price": 22000,
                        "price_level": "typical",
                        "typical_price_range": [20000, 30000],
                        "airline": "ANA",
                        "google_flights_url": "https://www.google.com/travel/flights?hl=ja",
                    }
                ],
                "cheapest": {
                    "outbound_date": start.isoformat(),
                    "return_date": (start + timedelta(days=2)).isoformat(),
                    "nights": 2,
                    "lowest_price": 22000,
                    "price_level": "typical",
                    "typical_price_range": [20000, 30000],
                    "airline": "ANA",
                    "google_flights_url": "https://www.google.com/travel/flights?hl=ja",
                },
                "searched_at": "2026-12-17T19:30+09:00",
                "fallback_url": "https://www.google.com/travel/flights?hl=ja",
                "error": None,
            },
        )
        both_resp = tc.post(
            f"/api/trips/{tid}/flight-search",
            json={
                "departure_id": "NRT",
                "arrival_id": "KIX",
                "transit_origin": "新宿",
                "transit_destination": "新大阪",
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "nights": 2,
                "adults": 1,
                "search_flights": True,
                "search_hotels": False,
                "transport_modes": ["飛行機", "新幹線", "電車", "路線バス"],
                "transport_sort_by": "fastest",
            },
        )
        assert both_resp.status_code == 200
        both_data = both_resp.json()
        assert both_data["departure_id"] == "NRT"
        assert both_data["arrival_id"] == "KIX"
        assert both_data["transit_origin"] == "新宿"
        assert both_data["transit_destination"] == "新大阪"
        plane_rt = next(r for r in both_data["transit_routes"] if r["mode"] == "飛行機")
        shinkansen_rt = next(r for r in both_data["transit_routes"] if r["mode"] == "新幹線")
        assert "NRT" in plane_rt["route_summary"] and "KIX" in plane_rt["route_summary"]
        assert "新宿" in shinkansen_rt["route_summary"] and "新大阪" in shinkansen_rt["route_summary"]

        at2 = AppTest.from_file(APP_PATH, default_timeout=15)
        at2.run()
        at2.button(key=f"sidebar_trip_btn_{tid}").click().run()
        at2.button(key="home_go_plan_btn").click().run()
        assert not at2.exception
        assert any(t.key == f"ts_orig_{tid}" for t in at2.text_input)
        assert any(t.key == f"ts_dest_{tid}" for t in at2.text_input)
        rendered_md2 = "\n".join(m.value for m in at2.markdown)
        assert "飛行機 vs それ以外（所要時間・金額比較）" in rendered_md2

        at2.button(key=f"apply_best_transit_{tid}").click().run()
        assert not at2.exception
        bookings = tc.get(f"/api/trips/{tid}/bookings").json()
        assert any(b["type"] == "新幹線" for b in bookings)

        # Even if SerpApi fails (e.g. missing SERPAPI_KEY), ground transit routes are still saved & shown
        monkeypatch.setattr(
            "backend.routers.trips.search_flights_serpapi",
            lambda **kwargs: {
                "departure_id": "HND",
                "arrival_id": "ITM",
                "adults": 1,
                "total_patterns": 1,
                "compared_patterns": 1,
                "candidates": [],
                "cheapest": None,
                "searched_at": "2026-12-17T20:05+09:00",
                "fallback_url": "https://www.google.com/travel/flights?hl=ja",
                "error": "SERPAPI_KEY が未設定です",
            },
        )
        fail_flight_resp = tc.post(
            f"/api/trips/{tid}/flight-search",
            json={
                "departure_id": "HND",
                "arrival_id": "ITM",
                "transit_origin": "東京駅",
                "transit_destination": "京都駅",
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "nights": 2,
                "adults": 1,
                "search_flights": True,
                "search_hotels": False,
                "transport_modes": ["飛行機", "新幹線", "電車", "路線バス"],
                "transport_sort_by": "fastest",
            },
        )
        assert fail_flight_resp.status_code == 200
        saved_after_fail = tc.get(f"/api/trips/{tid}").json()
        assert saved_after_fail["flight_search_results"]["transit_origin"] == "東京駅"
        assert saved_after_fail["flight_search_results"]["transit_destination"] == "京都駅"
        assert any(
            r["mode"] == "新幹線"
            for r in saved_after_fail["flight_search_results"]["transit_routes"]
        )


def test_mapbox_route_map_uses_mapbox_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from backend.config import get_mapbox_key

    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MAPBOX_TOKEN", "pk.test_mapbox_token")
    assert get_mapbox_key() == "pk.test_mapbox_token"

    init_db()
    start = date.today() + timedelta(days=5)
    end = start + timedelta(days=2)
    with TestClient(app) as tc:
        trip = tc.post(
            "/api/trips",
            json={
                "title": "Mapboxルートテスト",
                "origin": "東京駅",
                "destination": "京都駅",
                "start_window": start.isoformat(),
                "end_window": end.isoformat(),
                "nights": 2,
                "budget": 50000,
            },
        ).json()
        tid = trip["id"]

        import pydeck as pdk
        import requests
        import streamlit as st

        def fake_requests_get(url: str, **kwargs: Any) -> Any:
            class _Resp:
                def raise_for_status(self) -> None:
                    return None

                def json(self) -> dict[str, Any]:
                    if "geocoding" in url:
                        if "%E6%9D%B1%E4%BA%AC" in url or "東京" in url:
                            return {"features": [{"center": [139.7671, 35.6812]}]}
                        return {"features": [{"center": [135.7588, 34.9858]}]}
                    return {
                        "routes": [
                            {
                                "geometry": {
                                    "coordinates": [[139.7671, 35.6812], [135.7588, 34.9858]]
                                }
                            }
                        ]
                    }

            return _Resp()

        monkeypatch.setattr(requests, "get", fake_requests_get)

        captured_decks: list[Any] = []
        monkeypatch.setattr(
            st,
            "pydeck_chart",
            lambda deck, **kwargs: captured_decks.append(deck),
        )
        assert isinstance(pdk.Deck(map_provider="mapbox"), pdk.Deck)

        at = AppTest.from_file(APP_PATH, default_timeout=15)
        at.run()
        at.button(key=f"sidebar_trip_btn_{tid}").click().run()
        at.button(key="home_go_plan_btn").click().run()
        assert not at.exception
        assert captured_decks, "Expected pydeck_chart to be called for route map"
        assert '"mapProvider": "mapbox"' in captured_decks[0].to_json()
