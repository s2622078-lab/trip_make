"""Tests for page reload persistence (query_params + cookies) and strict multi-user trip isolation."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend.db import init_db
from backend.main import app

APP_PATH = Path(__file__).resolve().parent.parent / "frontend" / "app.py"


def test_isolated_session_hides_other_users_trips_even_on_sqlite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TRIP_MAKE_ISOLATED_SESSIONS", "1")
    monkeypatch.delenv("API_BASE_URL", raising=False)
    init_db()

    with TestClient(app) as tc:
        secret_trip = tc.post(
            "/api/trips",
            json={
                "title": "他人の秘密旅行",
                "origin": "東京",
                "destination": "沖縄",
                "start_window": "2026-10-01",
                "end_window": "2026-10-05",
                "nights": 2,
                "budget": 50000,
            },
        ).json()
        tc.post(
            "/api/visited-regions",
            json={"region_code": "JP-47", "trip_id": secret_trip["id"]},
        )

    # Another visitor opens the web app fresh -> must see ZERO trips and ZERO visited regions
    visitor = AppTest.from_file(APP_PATH, default_timeout=15)
    visitor.run()
    assert not visitor.exception
    assert "selected_trip_id" not in visitor.session_state
    sidebar_labels = [b.label for b in visitor.sidebar.button]
    assert not any("沖縄" in lbl for lbl in sidebar_labels)
    rendered_md = "\n".join(m.value for m in visitor.markdown)
    assert "訪問都道府県 <strong>0</strong> / 47" in rendered_md


def test_reload_preserves_created_and_joined_trips_via_query_params_and_cookies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TRIP_MAKE_ISOLATED_SESSIONS", "1")
    monkeypatch.delenv("API_BASE_URL", raising=False)
    init_db()

    with TestClient(app) as tc:
        other_trip = tc.post(
            "/api/trips",
            json={
                "title": "別グループの北海道",
                "origin": "東京",
                "destination": "札幌",
                "start_window": "2026-11-01",
                "end_window": "2026-11-05",
                "nights": 2,
                "budget": 70000,
            },
        ).json()

    # 1. User A creates a new trip from Home
    user_a = AppTest.from_file(APP_PATH, default_timeout=15)
    user_a.run()
    user_a.text_input[0].input("京都紅葉旅")
    user_a.text_input[2].input("京都")
    [b for b in user_a.main.button if b.label == "この条件で旅行を作成する"][0].click().run()
    assert not user_a.exception

    created_id = user_a.session_state["selected_trip_id"]
    shares_qp = user_a.query_params["shares"]
    share_qp = user_a.query_params["share"]
    assert shares_qp == share_qp
    assert len(share_qp) == 8

    # 2. Simulate full browser reload with URL query_params (fresh AppTest = empty session_state)
    reloaded_qp = AppTest.from_file(APP_PATH, default_timeout=15)
    reloaded_qp.query_params["page"] = "plan"
    reloaded_qp.query_params["shares"] = shares_qp
    reloaded_qp.query_params["share"] = share_qp
    reloaded_qp.run()
    assert not reloaded_qp.exception
    assert reloaded_qp.session_state["selected_trip_id"] == created_id
    assert any("京都" in b.label for b in reloaded_qp.sidebar.button)
    assert not any("札幌" in b.label for b in reloaded_qp.sidebar.button)

    # 3. Simulate reload on bare root URL (no query_params) using persisted browser cookies
    import streamlit as st

    monkeypatch.setattr(
        st,
        "context",
        SimpleNamespace(
            cookies={
                "tm_share_ids": share_qp,
                "tm_selected_share": share_qp,
            }
        ),
        raising=False,
    )
    reloaded_cookie = AppTest.from_file(APP_PATH, default_timeout=15)
    reloaded_cookie.run()
    assert not reloaded_cookie.exception
    assert reloaded_cookie.session_state["selected_trip_id"] == created_id
    assert any("京都" in b.label for b in reloaded_cookie.sidebar.button)
    assert not any(other_trip["destination"] in b.label for b in reloaded_cookie.sidebar.button)
