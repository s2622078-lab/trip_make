"""Tests for まとめ gallery fullscreen preview modal, selection UI, and collage handoff."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from streamlit.testing.v1 import AppTest

from backend.db import init_db
from backend.main import app
from frontend.api_client import ApiClient, ApiClientError
from frontend.photo_viewer import _VIEWER_CSS, _VIEWER_HTML, _VIEWER_JS

APP_PATH = Path(__file__).resolve().parent.parent / "frontend" / "app.py"


@pytest.fixture()
def isolated_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    init_db()
    with TestClient(app) as tc:

        def fake_request(self: ApiClient, method: str, path: str, **kwargs: Any) -> Any:
            kwargs.pop("timeout", None)
            resp = tc.request(method, path, **kwargs)
            if resp.status_code >= 400:
                detail = resp.text
                try:
                    detail = resp.json().get("detail", detail)
                except Exception:
                    pass
                raise ApiClientError(f"APIエラー ({resp.status_code}): {detail}")
            if resp.status_code == 204 or not resp.content:
                return None
            if "application/json" in resp.headers.get("content-type", ""):
                return resp.json()
            return resp.content

        monkeypatch.setattr(ApiClient, "_request", fake_request)
        yield tc


def test_fullscreen_viewer_component_assets_have_swipe_keys_and_cleanup() -> None:
    # Fullscreen black overlay, controls, counter, selection toggle, and CTA
    assert "position: fixed;" in _VIEWER_CSS
    assert "inset: 0;" in _VIEWER_CSS
    assert 'data-role="close"' in _VIEWER_HTML
    assert 'data-role="toggle-select"' in _VIEWER_HTML
    assert 'data-role="prev"' in _VIEWER_HTML
    assert 'data-role="next"' in _VIEWER_HTML
    assert 'data-role="counter"' in _VIEWER_HTML
    assert 'data-role="create-collage"' in _VIEWER_HTML

    # Keyboard navigation, touch swipe, scroll lock, and listener cleanup
    for token in (
        "ArrowLeft",
        "ArrowRight",
        "Escape",
        "addEventListener(\"keydown\"",
        "removeEventListener(\"keydown\"",
        "touchstart",
        "touchmove",
        "touchend",
        'htmlEl.style.overflow = "hidden"',
        'bodyEl.style.overflow = "hidden"',
        "return cleanup;",
    ):
        assert token in _VIEWER_JS


def test_gallery_selection_fullscreen_open_and_collage_handoff(isolated_api: TestClient) -> None:
    trip = isolated_api.post(
        "/api/trips",
        json={
            "title": "京都フォト散歩",
            "origin": "東京",
            "destination": "京都",
            "start_window": "2026-10-10",
            "end_window": "2026-10-14",
            "nights": 2,
            "budget": 50000,
        },
    ).json()
    tid = trip["id"]

    photos = []
    for name, col in [
        ("kiyomizu.jpg", (20, 120, 220)),
        ("arashiyama.jpg", (30, 180, 90)),
        ("fushimi.jpg", (220, 90, 40)),
    ]:
        buf = BytesIO()
        Image.new("RGB", (180, 135), color=col).save(buf, format="JPEG")
        res = isolated_api.post(
            f"/api/trips/{tid}/photos",
            files={"file": (name, buf.getvalue(), "image/jpeg")},
        ).json()
        photos.append(res)

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    assert not at.exception

    # Navigate to まとめ edit page
    at.button(key=f"home_summary_edit_{tid}").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "summary"
    assert at.session_state["summary_editing_trip_id"] == tid

    # Initially 0 selected -> sticky footer CTA is disabled
    assert at.button(key=f"gallery_create_collage_btn_{tid}").disabled is True

    # Tap second photo thumbnail to open the fullscreen viewer
    second_pid = photos[1]["id"]
    at.button(key=f"summary_zoom_photo_{second_pid}").click().run()
    assert not at.exception
    assert at.session_state[f"photo_viewer_open_{tid}"] is True
    assert at.session_state[f"photo_viewer_index_{tid}"] == 1

    # Select two photos on the gallery cards and verify visual highlight + sticky footer handoff
    p0_id = photos[0]["id"]
    p2_id = photos[2]["id"]
    at.checkbox(key=f"sel_photo_{p0_id}").check().run()
    at.checkbox(key=f"sel_photo_{p2_id}").check().run()
    assert not at.exception

    rendered_md = "\n".join(m.value for m in at.markdown)
    assert "✓ 選択中" in rendered_md
    assert "選択中: 2枚" in rendered_md

    cta = at.button(key=f"gallery_create_collage_btn_{tid}")
    assert cta.disabled is False
    cta.click().run()
    assert not at.exception

    # Selected photos are transferred to the existing collage multiselect
    assert set(at.session_state[f"col_photos_{tid}"]) == {p0_id, p2_id}

    # Existing collage generation works with transferred photos
    at.button(key=f"gen_col_btn_{tid}").click().run()
    assert not at.exception
    assert f"collage_png_{tid}" in at.session_state


def test_fullscreen_viewer_create_collage_action_updates_selection_without_widget_error(
    isolated_api: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import frontend.tabs.summary as summary_mod

    trip = isolated_api.post(
        "/api/trips",
        json={
            "title": "札幌フォト旅",
            "origin": "東京",
            "destination": "札幌",
            "start_window": "2026-10-10",
            "end_window": "2026-10-14",
            "nights": 2,
            "budget": 50000,
        },
    ).json()
    tid = trip["id"]

    photos = []
    for name, col in [("a.jpg", (20, 120, 220)), ("b.jpg", (220, 90, 40))]:
        buf = BytesIO()
        Image.new("RGB", (120, 90), color=col).save(buf, format="JPEG")
        photos.append(
            isolated_api.post(
                f"/api/trips/{tid}/photos",
                files={"file": (name, buf.getvalue(), "image/jpeg")},
            ).json()
        )

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    at.button(key=f"home_summary_edit_{tid}").click().run()
    assert not at.exception

    p0_id, p1_id = photos[0]["id"], photos[1]["id"]
    at.button(key=f"summary_zoom_photo_{p0_id}").click().run()
    assert not at.exception
    assert at.session_state[f"photo_viewer_open_{tid}"] is True

    # Simulate the fullscreen modal returning a create_collage action with p1 selected
    called = {"count": 0}

    def fake_viewer(**kwargs: Any) -> dict[str, Any] | None:
        called["count"] += 1
        if called["count"] == 1:
            return {"type": "create_collage", "selected_ids": [p1_id]}
        return None

    monkeypatch.setattr(summary_mod, "render_fullscreen_photo_viewer", fake_viewer)
    at.run()
    assert not at.exception
    assert at.session_state[f"photo_viewer_open_{tid}"] is False
    assert at.session_state[f"sel_photo_{p0_id}"] is False
    assert at.session_state[f"sel_photo_{p1_id}"] is True
    assert at.session_state[f"col_photos_{tid}"] == [p1_id]
    rendered_md = "\n".join(m.value for m in at.markdown)
    assert "選択中: 1枚" in rendered_md
