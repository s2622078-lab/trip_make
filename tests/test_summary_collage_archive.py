"""Streamlit AppTest verifying saved collages persistence, empty state, preview, and deletion."""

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
from backend.services.collage import (
    DEFAULT_NEWSPAPER_BODY,
    DEFAULT_NEWSPAPER_CAPTION,
    DEFAULT_NEWSPAPER_FOOTER,
    DEFAULT_NEWSPAPER_HEADLINE,
)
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


def test_saved_collages_empty_save_preview_and_delete_ui(isolated_api: TestClient) -> None:
    trip = isolated_api.post(
        "/api/trips",
        json={
            "title": "沖縄まとめ旅",
            "origin": "東京",
            "destination": "沖縄",
            "start_window": "2026-10-01",
            "end_window": "2026-10-05",
            "nights": 2,
            "budget": 60000,
        },
    ).json()
    tid = trip["id"]

    buf = BytesIO()
    Image.new("RGB", (160, 120), color=(20, 150, 210)).save(buf, format="JPEG")
    saved_pid = isolated_api.post(
        f"/api/trips/{tid}/photos",
        files={"file": ("umi.jpg", buf.getvalue(), "image/jpeg")},
    ).json()["id"]

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    assert not at.exception

    at.button(key=f"home_summary_edit_{tid}").click().run()
    assert not at.exception

    # Empty state message is shown before any collage is saved
    assert any("まだ作成されたコラージュはありません" in i.value for i in at.info)

    # Switch to newspaper template -> inputs start empty with Japanese guide placeholders
    at.selectbox(key=f"col_tpl_{tid}").select("newspaper").run()
    assert not at.exception
    assert at.text_input(key=f"col_news_date_{tid}").value == ""
    assert at.text_input(key=f"col_headline_{tid}").value == ""
    assert (
        at.text_input(key=f"col_headline_{tid}").placeholder
        == DEFAULT_NEWSPAPER_HEADLINE
    )
    assert at.text_area(key=f"col_body_{tid}").value == ""
    assert (
        at.text_area(key=f"col_body_{tid}").placeholder
        == DEFAULT_NEWSPAPER_BODY
    )
    assert at.text_input(key=f"col_footer_{tid}").value == ""
    assert (
        at.text_input(key=f"col_footer_{tid}").placeholder
        == DEFAULT_NEWSPAPER_FOOTER
    )
    assert at.text_input(key=f"col_news_cap_{tid}_1_{saved_pid}").value == ""
    assert (
        at.text_input(key=f"col_news_cap_{tid}_1_{saved_pid}").placeholder
        == DEFAULT_NEWSPAPER_CAPTION
    )

    # Blank submission still succeeds cleanly using placeholder fallbacks
    at.button(key=f"gen_col_btn_{tid}").click().run()
    assert not at.exception
    assert f"collage_png_{tid}" in at.session_state

    # User can type custom headline and generate/save collage preview
    at.text_input(key=f"col_headline_{tid}").input("沖縄ブルーメモリー")
    at.button(key=f"gen_col_btn_{tid}").click().run()
    assert not at.exception
    assert f"collage_png_{tid}" in at.session_state

    at.button(key=f"save_col_btn_{tid}").click().run()
    assert not at.exception

    saved = isolated_api.get(f"/api/trips/{tid}/collages").json()
    assert len(saved) == 1
    cid = saved[0]["id"]
    assert saved[0]["title"] == "沖縄ブルーメモリー"

    # Saved collage card is displayed and clicking it opens fullscreen preview
    rendered_md = "\n".join(m.value for m in at.markdown)
    assert "沖縄ブルーメモリー" in rendered_md
    assert not any("まだ作成されたコラージュはありません" in i.value for i in at.info)

    at.button(key=f"summary_zoom_collage_{cid}").click().run()
    assert not at.exception
    assert at.session_state[f"collage_viewer_open_{tid}"] is True
    assert at.session_state[f"collage_viewer_index_{tid}"] == 0

    # Delete saved collage -> returns to empty state
    at.button(key=f"del_saved_collage_{cid}").click().run()
    assert not at.exception
    assert isolated_api.get(f"/api/trips/{tid}/collages").json() == []
    assert any("まだ作成されたコラージュはありません" in i.value for i in at.info)
