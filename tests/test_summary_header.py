"""Streamlit AppTest verifying まとめ header photo selection and display."""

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


def test_summary_header_photo_picker_and_display(isolated_api: TestClient) -> None:
    trip = isolated_api.post(
        "/api/trips",
        json={
            "title": "長崎写真旅",
            "origin": "東京",
            "destination": "長崎",
            "start_window": "2026-11-01",
            "end_window": "2026-11-04",
            "nights": 2,
            "budget": 50000,
        },
    ).json()
    tid = trip["id"]

    photos = []
    for name, col in [("spot_a.jpg", (20, 140, 220)), ("spot_b.jpg", (230, 110, 40))]:
        buf = BytesIO()
        Image.new("RGB", (160, 120), color=col).save(buf, format="JPEG")
        res = isolated_api.post(
            f"/api/trips/{tid}/photos",
            files={"file": (name, buf.getvalue(), "image/jpeg")},
        ).json()
        photos.append(res)

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    assert not at.exception

    # Open まとめ edit mode from Home
    at.button(key=f"home_summary_edit_{tid}").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "summary"
    assert at.session_state["summary_editing_trip_id"] == tid

    # Select first uploaded photo as header using card button
    p1_id = photos[0]["id"]
    at.button(key=f"set_header_photo_{p1_id}").click().run()
    assert not at.exception

    updated_trip = isolated_api.get(f"/api/trips/{tid}").json()
    assert updated_trip["header_photo_id"] == p1_id
    assert updated_trip["header_image_url"] == photos[0]["image_url"]

    # Hero banner and photo card in まとめ編集 now show clear "選択済み" indicators
    rendered_md = "\n".join(m.value for m in at.markdown)
    assert "まとめヘッダー画像" in rendered_md
    assert "ヘッダー画像に選択済み" in rendered_md
    assert "ヘッダーに選択済み" in rendered_md
    assert "ヘッダー選択済み" in rendered_md
    assert at.button(key=f"clear_header_photo_{p1_id}").label == "選択済み（解除）"

    # Switch to second photo via selectbox + apply button
    p2_id = photos[1]["id"]
    at.selectbox(key=f"header_photo_sel_{tid}").select(p2_id).run()
    at.button(key=f"apply_header_photo_btn_{tid}").click().run()
    assert not at.exception
    assert isolated_api.get(f"/api/trips/{tid}").json()["header_photo_id"] == p2_id

    # Navigate back to まとめ一覧 and Home without errors
    at.button(key="summary_back_to_list_btn").click().run()
    assert not at.exception
    at.button(key="back_home_btn_summary_list").click().run()
    assert not at.exception

    # Re-enter まとめ編集 and clear header photo
    at.button(key=f"home_summary_edit_{tid}").click().run()
    assert not at.exception
    at.button(key=f"clear_header_photo_{p2_id}").click().run()
    assert not at.exception
    assert isolated_api.get(f"/api/trips/{tid}").json()["header_photo_id"] is None
