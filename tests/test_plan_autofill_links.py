"""Unit tests for plan.py search-box autofill URL builders."""

from __future__ import annotations

from datetime import date

import streamlit as st

from frontend.tabs.plan import (
    _build_autofilled_lodging_urls,
    _build_autofilled_transport_url,
    _get_search_box_params,
    _resolve_plan_link_dates,
)


def test_resolve_plan_link_dates_uses_window_start_and_nights() -> None:
    s_d, e_d = _resolve_plan_link_dates(date(2027, 1, 1), 2)
    assert (s_d, e_d) == (date(2027, 1, 1), date(2027, 1, 3))


def test_autofilled_transport_and_lodging_urls() -> None:
    params = {
        "dep_code": "HND",
        "arr_code": "KIX",
        "nights": 2,
        "adults": 1,
        "transit_orig": "東京",
        "transit_dest": "大阪",
        "hotel_query": "大阪",
    }
    start_d = date(2027, 1, 1)
    end_d = date(2027, 1, 3)

    flight_url, _ = _build_autofilled_transport_url(
        "LCC（格安航空券）", "https://example.com", "Google Flights", params, start_d, end_d
    )
    assert "google.com/travel/flights" in flight_url
    assert "HND" in flight_url
    assert "KIX" in flight_url
    assert "2027-01-01" in flight_url
    assert "2027-01-03" in flight_url
    assert "1%20adults" in flight_url

    shinkansen_url, _ = _build_autofilled_transport_url(
        "新幹線（早割・EX）", "https://example.com", "えきねっと", params, start_d, end_d
    )
    assert "transit.yahoo.co.jp/search/result" in shinkansen_url
    assert "y=2027&m=01&d=01" in shinkansen_url
    assert "shin=1" in shinkansen_url

    bus_url, _ = _build_autofilled_transport_url(
        "高速バス・夜行バス", "https://example.com", "高速バス", params, start_d, end_d
    )
    assert "transit.yahoo.co.jp/search/result" in bus_url
    assert "hb=1&lb=1" in bus_url

    lodging_urls = _build_autofilled_lodging_urls(params, start_d, end_d)
    assert "kw.travel.rakuten.co.jp/keyword/Search.do" in lodging_urls["rakuten_travel"]
    assert "f_query=%91%E5%8D%E3" in lodging_urls["rakuten_travel"]
    assert "f_nen1=2027&f_tuki1=1&f_hi1=1" in lodging_urls["rakuten_travel"]
    assert "f_nen2=2027&f_tuki2=1&f_hi2=3" in lodging_urls["rakuten_travel"]
    assert "f_otona_su=1" in lodging_urls["rakuten_travel"]
    assert "f_sort=price_asc" not in lodging_urls["rakuten_travel"]
    assert "dates=2027-01-01,2027-01-03" in lodging_urls["google_hotels"]
    assert "adults=1" in lodging_urls["google_hotels"]


def test_get_search_box_params_reads_session_state(monkeypatch) -> None:
    fake_state = {
        "fs_dep_99": "hnd",
        "fs_arr_99": "kix",
        "fs_nights_99": 2,
        "fs_adults_99": 1,
        "ts_orig_99": "東京",
        "ts_dest_99": "大阪",
        "fs_start_99": date(2027, 1, 1),
        "fs_end_99": date(2027, 1, 15),
        "hs_query_99": "難波",
    }
    monkeypatch.setattr(st, "session_state", fake_state)
    trip = {
        "id": 99,
        "origin": "東京",
        "destination": "京都",
        "start_window": "2027-01-01",
        "end_window": "2027-01-15",
        "nights": 3,
    }
    params = _get_search_box_params(trip, None)
    assert params["dep_code"] == "HND"
    assert params["arr_code"] == "KIX"
    assert params["nights"] == 2
    assert params["adults"] == 1
    assert params["transit_orig"] == "東京"
    assert params["transit_dest"] == "大阪"
    assert params["hotel_query"] == "難波"
    assert params["start_date"] == date(2027, 1, 1)
    assert params["end_date"] == date(2027, 1, 15)


def test_search_flights_extracts_outbound_and_return_times() -> None:
    import httpx
    from backend.services.flight_search import clear_flight_cache, search_flights_serpapi

    clear_flight_cache()

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        if "departure_token" in params:
            return httpx.Response(
                200,
                json={
                    "best_flights": [
                        {
                            "price": 24000,
                            "flights": [
                                {
                                    "airline": "ANA",
                                    "departure_airport": {"time": "2027-01-03 18:10"},
                                    "arrival_airport": {"time": "2027-01-03 19:25"},
                                }
                            ],
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "price_insights": {"lowest_price": 24000, "price_level": "low"},
                "best_flights": [
                    {
                        "price": 24000,
                        "departure_token": "tok_ret_1",
                        "flights": [
                            {
                                "airline": "ANA",
                                "departure_airport": {"time": "2027-01-01 08:15"},
                                "arrival_airport": {"time": "2027-01-01 09:30"},
                            }
                        ],
                    }
                ],
            },
        )

    res = search_flights_serpapi(
        departure_id="HND",
        arrival_id="KIX",
        start_date=date(2027, 1, 1),
        end_date=date(2027, 1, 3),
        nights=2,
        api_key="dummy_key",
        transport=httpx.MockTransport(handler),
    )
    ch = res["cheapest"]
    assert ch is not None
    assert ch["outbound_departure_time"] == "08:15"
    assert ch["outbound_arrival_time"] == "09:30"
    assert ch["return_departure_time"] == "18:10"
    assert ch["return_arrival_time"] == "19:25"
