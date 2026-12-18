"""End-to-end tests for FastAPI backend, SQLite persistence, EXIF geo, and collage."""

from __future__ import annotations

from fractions import Fraction
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import ExifTags, Image

from backend.db import init_db
from backend.main import app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    init_db()
    with TestClient(app) as tc:
        yield tc


def _make_jpeg_with_gps(lat_dms, lat_ref: str, lon_dms, lon_ref: str, dt: str) -> bytes:
    img = Image.new("RGB", (320, 240), color=(30, 144, 255))
    exif = Image.Exif()
    exif[306] = dt
    exif[ExifTags.Base.GPSInfo] = {
        1: lat_ref,
        2: lat_dms,
        3: lon_ref,
        4: lon_dms,
    }
    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def test_starts_empty_with_zero_mock_data(client: TestClient) -> None:
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/trips").json() == []
    assert client.get("/api/visited-regions").json() == []
    prefs = client.get("/api/prefectures").json()
    assert len(prefs) == 47


def test_trip_crud_date_patterns_and_cheapest_ranking(client: TestClient) -> None:
    # 2026-09-01..2026-09-08 with 3 nights and must_include 2026-09-05:
    # valid starts: 09-02..09-05 (4 patterns: 2-5, 3-6, 4-7, 5-8)
    create_resp = client.post(
        "/api/trips",
        json={
            "title": "秋の大阪ゆる旅",
            "origin": "東京",
            "destination": "大阪",
            "start_window": "2026-09-01",
            "end_window": "2026-09-08",
            "nights": 3,
            "must_include_date": "2026-09-05",
            "budget": 50000,
        },
    )
    assert create_resp.status_code == 201
    trip = create_resp.json()
    trip_id = trip["id"]

    patterns = client.get(f"/api/trips/{trip_id}/date-patterns").json()
    assert [(p["start_date"], p["end_date"]) for p in patterns] == [
        ("2026-09-02", "2026-09-05"),
        ("2026-09-03", "2026-09-06"),
        ("2026-09-04", "2026-09-07"),
        ("2026-09-05", "2026-09-08"),
    ]
    assert all(not p["has_price"] for p in patterns)
    assert "google_flights" in patterns[0]["search_urls"]
    assert "rakuten_travel" in patterns[0]["search_urls"]
    assert "jalan" in patterns[0]["search_urls"]

    # Record real prices for 2 patterns; cheaper one should rank first
    r1 = client.put(
        f"/api/trips/{trip_id}/date-candidates",
        json={
            "start_date": "2026-09-02",
            "end_date": "2026-09-05",
            "transport_cost": 18000,
            "lodging_cost": 15000,
            "memo": "LCC+ホステル",
        },
    )
    assert r1.status_code == 200

    r2 = client.put(
        f"/api/trips/{trip_id}/date-candidates",
        json={
            "start_date": "2026-09-04",
            "end_date": "2026-09-07",
            "transport_cost": 11000,
            "lodging_cost": 12000,
            "memo": "夜行バス+ゲストハウス",
        },
    )
    assert r2.status_code == 200

    ranked = client.get(f"/api/trips/{trip_id}/date-patterns").json()
    assert ranked[0]["start_date"] == "2026-09-04"
    assert ranked[0]["total_cost"] == 23000
    assert ranked[1]["start_date"] == "2026-09-02"
    assert ranked[1]["total_cost"] == 33000
    assert ranked[2]["has_price"] is False

    # Confirm cheapest start date
    patch_resp = client.patch(
        f"/api/trips/{trip_id}", json={"confirmed_start_date": "2026-09-04"}
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["confirmed_start_date"] == "2026-09-04"

    # Without must_include_date, 09-01..09-08 with 3 nights gives 5 patterns
    clear_resp = client.patch(
        f"/api/trips/{trip_id}", json={"clear_must_include_date": True}
    )
    assert clear_resp.status_code == 200
    assert len(client.get(f"/api/trips/{trip_id}/date-patterns").json()) == 5

    # Delete trip
    assert client.delete(f"/api/trips/{trip_id}").status_code == 204
    assert client.get(f"/api/trips/{trip_id}").status_code == 404


def test_bookings_parser_wish_items_and_budget_summary(client: TestClient) -> None:
    trip = client.post(
        "/api/trips",
        json={
            "title": "福岡グルメ旅",
            "origin": "東京",
            "destination": "福岡",
            "start_window": "2026-10-01",
            "end_window": "2026-10-10",
            "nights": 2,
            "confirmed_start_date": "2026-10-02",
            "budget": 40000,
        },
    ).json()
    tid = trip["id"]

    # Parse booking email
    parsed_b = client.post(
        "/api/bookings/parse",
        json={
            "text": (
                "ホテル名: 博多ゲストハウス〇〇\n"
                "チェックイン: 2026/10/02\n"
                "合計: ¥8,400\n"
                "https://travel.rakuten.co.jp/HOTEL/12345/"
            )
        },
    ).json()
    assert parsed_b["type"] == "宿"
    assert parsed_b["title"] == "博多ゲストハウス〇〇"
    assert parsed_b["cost"] == 8400
    assert parsed_b["date"] == "2026-10-02"
    assert "rakuten.co.jp" in parsed_b["booking_url"]

    # Create booking on day 1
    b_resp = client.post(
        f"/api/trips/{tid}/bookings",
        json={
            "type": parsed_b["type"],
            "title": parsed_b["title"],
            "cost": parsed_b["cost"],
            "booking_url": parsed_b["booking_url"],
            "date": parsed_b["date"],
            "day_number": 1,
        },
    )
    assert b_resp.status_code == 201

    # Parse wish share URL
    parsed_w = client.post(
        "/api/wish-items/parse-url",
        json={"text": "大濠公園 福岡県 https://maps.app.goo.gl/abcdef"},
    ).json()
    assert "大濠公園" in parsed_w["name"]
    assert parsed_w["url"] == "https://maps.app.goo.gl/abcdef"
    assert parsed_w["area"] == "福岡県"

    # Create 3 wish items in distinct areas on day 1 -> triggers area_warning
    for idx, (name, area, cost) in enumerate(
        [("スポットA", "博多", 1200), ("スポットB", "天神", 800), ("スポットC", "糸島", 1500)]
    ):
        w = client.post(
            f"/api/trips/{tid}/wish-items",
            json={
                "category": "場所",
                "name": name,
                "area": area,
                "budget_tier": "安い",
                "estimated_cost": cost,
                "assigned_day": 1,
            },
        )
        assert w.status_code == 201

    # Unassigned wish item
    w_unassigned = client.post(
        f"/api/trips/{tid}/wish-items",
        json={
            "category": "食",
            "name": "もつ鍋",
            "area": "博多",
            "budget_tier": "高め",
            "estimated_cost": 4000,
        },
    )
    assert w_unassigned.status_code == 201

    summary = client.get(f"/api/trips/{tid}/summary").json()
    assert summary["bookings_total"] == 8400
    assert summary["planned_wish_total"] == 3500
    assert summary["unassigned_wish_total"] == 4000
    assert summary["total_estimated"] == 11900
    assert summary["remaining"] == 28100
    assert len(summary["days"]) == 3  # 2 nights -> 3 days
    assert summary["days"][0]["subtotal"] == 11900
    assert summary["days"][0]["area_warning"] is True


def test_photo_exif_auto_region_collage_and_manual_regions(client: TestClient) -> None:
    trip = client.post(
        "/api/trips",
        json={
            "title": "東京散歩",
            "origin": "横浜",
            "destination": "東京",
            "start_window": "2026-11-01",
            "end_window": "2026-11-05",
            "nights": 1,
            "budget": 15000,
        },
    ).json()
    tid = trip["id"]

    # Tokyo Station coords ~ 35.6812 N, 139.7671 E
    jpeg_bytes = _make_jpeg_with_gps(
        lat_dms=(Fraction(35, 1), Fraction(40, 1), Fraction(5232, 100)),
        lat_ref="N",
        lon_dms=(Fraction(139, 1), Fraction(46, 1), Fraction(156, 100)),
        lon_ref="E",
        dt="2026:11:02 10:15:00",
    )

    up_resp = client.post(
        f"/api/trips/{tid}/photos",
        data={"day_number": "1"},
        files={"file": ("tokyo.jpg", jpeg_bytes, "image/jpeg")},
    )
    assert up_resp.status_code == 201
    photo = up_resp.json()
    assert photo["detected_region_code"] == "JP-13"
    assert photo["detected_region_name"] == "東京都"
    assert photo["taken_at"] == "2026-11-02 10:15:00"
    assert photo["auto_marked_region"]["region_code"] == "JP-13"
    assert photo["auto_marked_region"]["source"] == "exif"

    # Visited regions now includes JP-13 from EXIF
    visited = client.get(f"/api/visited-regions?trip_id={tid}").json()
    assert len(visited) == 1
    assert visited[0]["region_code"] == "JP-13"

    # Served uploaded image returns 200
    img_resp = client.get(photo["image_url"])
    assert img_resp.status_code == 200

    # Generate all 4 new collage templates
    fixed_size_templates = {
        "poster": {"date_text": "2026.12.17"},
        "gradient": {"date_text": "2026.12.15 - 12.17"},
        "newspaper": {},  # blank user inputs must render cleanly without crashing
    }
    for tpl, extra in fixed_size_templates.items():
        col_resp = client.post(
            f"/api/trips/{tid}/collage",
            json={
                "photo_ids": [photo["id"]],
                "template": tpl,
                **extra,
            },
        )
        assert col_resp.status_code == 200
        assert col_resp.headers["content-type"] == "image/png"
        with Image.open(BytesIO(col_resp.content)) as out_img:
            assert out_img.size == (1200, 1600)

    # Newspaper template with multi-line Japanese text and per-photo captions
    news_resp = client.post(
        f"/api/trips/{tid}/collage",
        json={
            "photo_ids": [photo["id"]],
            "template": "newspaper",
            "date_text": "2026.12.17",
            "headline": "年末年始お友達ツアー",
            "article_body": "朝早く集合して東京駅を出発。\n海辺を歩きながらたくさん写真を撮った一日でした。",
            "photo_captions": ["駅前の朝焼け"],
            "footer_memo": "晴れ / 東京",
        },
    )
    assert news_resp.status_code == 200
    with Image.open(BytesIO(news_resp.content)) as out_img:
        assert out_img.size == (1200, 1600)

    # Black grid template supports dynamic photo counts & remainder-row full-width stretch
    extra_photo_ids = [photo["id"]]
    for idx in range(4):
        p_buf = BytesIO()
        Image.new("RGB", (300, 200), color=(40 * idx + 20, 100, 180)).save(
            p_buf, format="JPEG"
        )
        up = client.post(
            f"/api/trips/{tid}/photos",
            files={"file": (f"extra_{idx}.jpg", p_buf.getvalue(), "image/jpeg")},
        )
        assert up.status_code == 201
        extra_photo_ids.append(up.json()["id"])

    grid_resp = client.post(
        f"/api/trips/{tid}/collage",
        json={
            "photo_ids": extra_photo_ids,  # 5 photos -> 3x2 grid with 2 stretched photos in last row
            "template": "black_grid",
            "border_size": "thick",
        },
    )
    assert grid_resp.status_code == 200
    with Image.open(BytesIO(grid_resp.content)) as out_img:
        assert out_img.size[0] == 1200
        assert out_img.size[1] > 0
        # thick border_size = 32px; photo corner at (32, 32) is sharp (no rounded black mask)
        assert out_img.getpixel((31, 31)) == (0, 0, 0)
        assert out_img.getpixel((32, 32)) != (0, 0, 0)

    # Newspaper template renders cleanly across 2..5 photos even with blank/fallback texts
    for count in (2, 3, 4, 5):
        n_resp = client.post(
            f"/api/trips/{tid}/collage",
            json={
                "photo_ids": extra_photo_ids[:count],
                "template": "newspaper",
            },
        )
        assert n_resp.status_code == 200
        with Image.open(BytesIO(n_resp.content)) as out_img:
            assert out_img.size == (1200, 1600)

    # Gradient template uses sharp-cornered per-photo extracted frame colors (not fixed white)
    red_buf = BytesIO()
    Image.new("RGB", (240, 240), color=(210, 45, 55)).save(red_buf, format="JPEG")
    blue_buf = BytesIO()
    Image.new("RGB", (240, 240), color=(35, 95, 210)).save(blue_buf, format="JPEG")
    red_p = client.post(
        f"/api/trips/{tid}/photos",
        files={"file": ("red.jpg", red_buf.getvalue(), "image/jpeg")},
    ).json()
    blue_p = client.post(
        f"/api/trips/{tid}/photos",
        files={"file": ("blue.jpg", blue_buf.getvalue(), "image/jpeg")},
    ).json()
    grad_resp = client.post(
        f"/api/trips/{tid}/collage",
        json={
            "photo_ids": [red_p["id"], blue_p["id"]],
            "template": "gradient",
            "date_text": "2026.12.18",
        },
    )
    assert grad_resp.status_code == 200
    with Image.open(BytesIO(grad_resp.content)) as out_img:
        assert out_img.size == (1200, 1600)
        # Central block starts at (100, 108) with 1000x1240 dimensions & 0px inner gap
        top_corner = out_img.getpixel((100, 108))
        assert top_corner != (255, 255, 255)
        assert top_corner[0] > top_corner[2]  # warm red-ish extracted frame color
        # Verify adjacent tiles touch directly at horizontal cut y = 108 + round(1240 * 0.62) = 877
        above_seam = out_img.getpixel((500, 876))
        below_seam = out_img.getpixel((500, 877))
        assert above_seam[0] > above_seam[2]  # top photo's bottom frame border
        assert below_seam[2] > below_seam[0]  # bottom photo's top frame border (0px gap)

    # Verify gradient mosaic supports 6 and 10+ photos cleanly without errors
    ten_ids = (extra_photo_ids + [red_p["id"], blue_p["id"]] * 3)[:10]
    for cnt in (6, 10):
        m_resp = client.post(
            f"/api/trips/{tid}/collage",
            json={
                "photo_ids": ten_ids[:cnt],
                "template": "gradient",
                "date_text": "2026.12.18",
            },
        )
        assert m_resp.status_code == 200
        with Image.open(BytesIO(m_resp.content)) as out_img:
            assert out_img.size == (1200, 1600)

    # Manual visited region add & delete
    man_resp = client.post(
        "/api/visited-regions", json={"region_code": "JP-14", "trip_id": tid}
    )
    assert man_resp.status_code == 201
    man_reg = man_resp.json()
    assert man_reg["region_name"] == "神奈川県"
    assert man_reg["source"] == "manual"

    assert client.delete(f"/api/visited-regions/{man_reg['id']}").status_code == 204
    assert client.delete(f"/api/photos/{photo['id']}").status_code == 204


def test_recommendations_mainland_island_unknown_and_wishlist(client: TestClient) -> None:
    # 1. Mainland route (東京 -> 山口) + saved Wish lodging
    t_main = client.post(
        "/api/trips",
        json={
            "title": "山口ゆる旅",
            "origin": "東京",
            "destination": "山口",
            "start_window": "2026-09-01",
            "end_window": "2026-09-08",
            "nights": 2,
            "budget": 50000,
        },
    ).json()
    client.post(
        f"/api/trips/{t_main['id']}/wish-items",
        json={
            "category": "宿",
            "name": "湯田温泉格安宿",
            "area": "山口",
            "budget_tier": "安い",
            "estimated_cost": 4500,
        },
    )
    rec_main = client.get(f"/api/trips/{t_main['id']}/recommendations")
    assert rec_main.status_code == 200
    data_main = rec_main.json()
    assert data_main["origin_prefecture"] == "東京都"
    assert data_main["destination_prefecture"] == "山口県"
    assert data_main["distance_km"] > 500
    tr_opts = data_main["transport_options"]
    assert tr_opts[0]["is_cheapest"] is True
    assert [o["estimated_cost"] for o in tr_opts] == sorted(o["estimated_cost"] for o in tr_opts)
    lo_opts = data_main["lodging_options"]
    assert lo_opts[0]["is_cheapest"] is True
    assert any(o["source"] == "wishlist" and "湯田温泉格安宿" in o["style"] for o in lo_opts)
    assert "rakuten_travel" in lo_opts[0]["search_urls"]

    # 2. Island route (東京 -> 沖縄) excludes land-only bus/shinkansen
    t_oki = client.post(
        "/api/trips",
        json={
            "title": "沖縄遠征",
            "origin": "羽田",
            "destination": "那覇",
            "start_window": "2026-10-01",
            "end_window": "2026-10-06",
            "nights": 2,
            "budget": 60000,
        },
    ).json()
    rec_oki = client.get(f"/api/trips/{t_oki['id']}/recommendations").json()
    modes = [o["mode"] for o in rec_oki["transport_options"]]
    assert any("LCC" in m for m in modes)
    assert not any("高速バス" in m or "新幹線" in m for m in modes)

    # 3. Unknown origin/destination fallback still returns valid recommendations
    t_unk = client.post(
        "/api/trips",
        json={
            "title": "未定の旅",
            "origin": "",
            "destination": "",
            "start_window": "2026-11-01",
            "end_window": "2026-11-05",
            "nights": 1,
            "budget": 30000,
        },
    ).json()
    rec_unk = client.get(f"/api/trips/{t_unk['id']}/recommendations")
    assert rec_unk.status_code == 200
    assert rec_unk.json()["distance_km"] is None
    assert len(rec_unk.json()["transport_options"]) >= 2
    assert len(rec_unk.json()["lodging_options"]) >= 3


def test_trip_collaboration_share_join_members_and_comments(client: TestClient) -> None:
    trip = client.post(
        "/api/trips",
        json={
            "title": "卒業旅行金沢",
            "origin": "東京",
            "destination": "金沢",
            "start_window": "2026-09-10",
            "end_window": "2026-09-15",
            "nights": 2,
            "budget": 60000,
        },
    ).json()
    tid = trip["id"]
    code = trip["share_code"]
    assert len(code) == 8

    # Creator ("自分" as 幹事) is enrolled automatically
    init_members = client.get(f"/api/trips/{tid}/members").json()
    assert [(m["name"], m["role"]) for m in init_members] == [("自分", "幹事")]

    # Add organizer directly
    m1 = client.post(
        f"/api/trips/{tid}/members",
        json={"name": "たろう", "role": "幹事"},
    )
    assert m1.status_code == 201
    assert m1.json()["role"] == "幹事"

    # Duplicate member name returns 409
    dup = client.post(
        f"/api/trips/{tid}/members",
        json={"name": "たろう", "role": "メンバー"},
    )
    assert dup.status_code == 409

    # Join via lowercase share code
    joined = client.post(
        "/api/trips/join",
        json={"share_code": code.lower(), "member_name": "はなこ"},
    )
    assert joined.status_code == 200
    assert joined.json()["trip"]["id"] == tid
    assert joined.json()["member"]["name"] == "はなこ"

    # Invalid share code returns 404
    bad_join = client.post(
        "/api/trips/join",
        json={"share_code": "INVALID0", "member_name": "じろう"},
    )
    assert bad_join.status_code == 404

    # Add & list & delete comment
    c1 = client.post(
        f"/api/trips/{tid}/comments",
        json={"author_name": "はなこ", "body": "兼六園は1日目に行きたい！"},
    )
    assert c1.status_code == 201
    comments = client.get(f"/api/trips/{tid}/comments").json()
    assert len(comments) == 1
    assert comments[0]["author_name"] == "はなこ"

    # Share summary includes members (自分 + たろう + はなこ = 3), per-person budget, and invite code
    client.post(
        f"/api/trips/{tid}/wish-items",
        json={
            "category": "場所",
            "name": "兼六園",
            "estimated_cost": 1500,
            "assigned_day": 1,
        },
    )
    share = client.get(f"/api/trips/{tid}/share")
    assert share.status_code == 200
    share_data = share.json()
    assert share_data["member_count"] == 3
    assert share_data["share_code"] == code
    assert "1人あたり概算目安: ¥500" in share_data["share_summary_text"]
    assert f"参加コード: {code}" in share_data["share_summary_text"]

    # Update member role & name via PATCH
    hanako_id = joined.json()["member"]["id"]
    upd_m = client.patch(
        f"/api/trips/{tid}/members/{hanako_id}",
        json={"name": "はなこ改", "role": "幹事"},
    )
    assert upd_m.status_code == 200
    assert upd_m.json()["name"] == "はなこ改"
    assert upd_m.json()["role"] == "幹事"

    # A second trip starts with "自分" and has its own independent member list
    trip2 = client.post(
        "/api/trips",
        json={
            "title": "家族で箱根",
            "origin": "東京",
            "destination": "箱根",
            "start_window": "2026-10-01",
            "end_window": "2026-10-03",
            "nights": 1,
            "budget": 40000,
        },
    ).json()
    assert [(m["name"], m["role"]) for m in client.get(f"/api/trips/{trip2['id']}/members").json()] == [
        ("自分", "幹事")
    ]
    assert (
        client.post(
            f"/api/trips/{trip2['id']}/members",
            json={"name": "さくら", "role": "メンバー"},
        ).status_code
        == 201
    )
    assert [m["name"] for m in client.get(f"/api/trips/{trip2['id']}/members").json()] == [
        "自分",
        "さくら",
    ]

    # Delete comment & member
    assert client.delete(f"/api/trips/{tid}/comments/{comments[0]['id']}").status_code == 204
    assert client.delete(f"/api/trips/{tid}/members/{m1.json()['id']}").status_code == 204
    assert len(client.get(f"/api/trips/{tid}/members").json()) == 2


def test_trip_summary_header_photo_selection_and_cleanup(client: TestClient) -> None:
    trip1 = client.post(
        "/api/trips",
        json={
            "title": "長崎ヘッダーテスト旅",
            "origin": "東京",
            "destination": "長崎",
            "start_window": "2026-11-01",
            "end_window": "2026-11-05",
            "nights": 2,
            "budget": 45000,
        },
    ).json()
    trip2 = client.post(
        "/api/trips",
        json={
            "title": "別旅行",
            "origin": "東京",
            "destination": "仙台",
            "start_window": "2026-11-10",
            "end_window": "2026-11-12",
            "nights": 1,
            "budget": 25000,
        },
    ).json()
    tid = trip1["id"]
    assert trip1["header_photo_id"] is None
    assert trip1["header_image_url"] is None

    buf1, buf2 = BytesIO(), BytesIO()
    Image.new("RGB", (120, 90), color=(10, 120, 220)).save(buf1, format="JPEG")
    Image.new("RGB", (120, 90), color=(220, 100, 40)).save(buf2, format="JPEG")
    p1 = client.post(
        f"/api/trips/{tid}/photos",
        files={"file": ("first.jpg", buf1.getvalue(), "image/jpeg")},
    ).json()
    p2 = client.post(
        f"/api/trips/{tid}/photos",
        files={"file": ("second.jpg", buf2.getvalue(), "image/jpeg")},
    ).json()
    other_p = client.post(
        f"/api/trips/{trip2['id']}/photos",
        files={"file": ("other.jpg", buf1.getvalue(), "image/jpeg")},
    ).json()

    # Reject photo from another trip
    bad = client.patch(f"/api/trips/{tid}", json={"header_photo_id": other_p["id"]})
    assert bad.status_code == 404

    # Set p1 as header photo
    upd = client.patch(f"/api/trips/{tid}", json={"header_photo_id": p1["id"]})
    assert upd.status_code == 200
    assert upd.json()["header_photo_id"] == p1["id"]
    assert upd.json()["header_image_url"] == p1["image_url"]

    # Switch to p2, then clear manually
    upd2 = client.patch(f"/api/trips/{tid}", json={"header_photo_id": p2["id"]})
    assert upd2.status_code == 200
    assert upd2.json()["header_photo_id"] == p2["id"]
    assert upd2.json()["header_image_url"] == p2["image_url"]

    # Deleting the chosen header photo clears header_photo_id automatically
    assert client.delete(f"/api/photos/{p2['id']}").status_code == 204
    after_del = client.get(f"/api/trips/{tid}").json()
    assert after_del["header_photo_id"] is None
    assert after_del["header_image_url"] is None

    # Set p1 again and clear via clear_header_photo
    client.patch(f"/api/trips/{tid}", json={"header_photo_id": p1["id"]})
    cleared = client.patch(f"/api/trips/{tid}", json={"clear_header_photo": True})
    assert cleared.status_code == 200
    assert cleared.json()["header_photo_id"] is None
    assert cleared.json()["header_image_url"] is None


def test_saved_collages_crud_and_trip_cascade_delete(client: TestClient) -> None:
    trip1 = client.post(
        "/api/trips",
        json={
            "title": "金沢フォト旅",
            "origin": "東京",
            "destination": "金沢",
            "start_window": "2026-10-01",
            "end_window": "2026-10-05",
            "nights": 2,
            "budget": 50000,
        },
    ).json()
    trip2 = client.post(
        "/api/trips",
        json={
            "title": "箱根温泉旅",
            "origin": "東京",
            "destination": "箱根",
            "start_window": "2026-11-01",
            "end_window": "2026-11-03",
            "nights": 1,
            "budget": 30000,
        },
    ).json()
    t1_id = trip1["id"]
    t2_id = trip2["id"]

    assert client.get(f"/api/trips/{t1_id}/collages").json() == []

    buf = BytesIO()
    Image.new("RGB", (160, 120), color=(30, 144, 255)).save(buf, format="JPEG")
    p1 = client.post(
        f"/api/trips/{t1_id}/photos",
        files={"file": ("kanazawa.jpg", buf.getvalue(), "image/jpeg")},
    ).json()

    # Save two collages on trip1
    c1 = client.post(
        f"/api/trips/{t1_id}/collages",
        json={
            "photo_ids": [p1["id"]],
            "template": "newspaper",
            "date_text": "2026.10.01",
            "headline": "金沢1日目",
            "footer_memo": "兼六園",
        },
    )
    assert c1.status_code == 201
    c1_data = c1.json()
    assert c1_data["trip_id"] == t1_id
    assert c1_data["title"] == "金沢1日目"
    assert c1_data["template"] == "newspaper"
    assert client.get(c1_data["image_url"]).status_code == 200

    c2 = client.post(
        f"/api/trips/{t1_id}/collages",
        json={
            "photo_ids": [p1["id"]],
            "template": "black_grid",
            "border_size": "thick",
        },
    )
    assert c2.status_code == 201
    c2_data = c2.json()

    # Listed newest-first and isolated per trip
    t1_list = client.get(f"/api/trips/{t1_id}/collages").json()
    assert [c["id"] for c in t1_list] == [c2_data["id"], c1_data["id"]]
    assert client.get(f"/api/trips/{t2_id}/collages").json() == []

    # Delete c1 -> file and DB record removed
    assert client.delete(f"/api/collages/{c1_data['id']}").status_code == 204
    assert client.get(c1_data["image_url"]).status_code == 404
    assert [c["id"] for c in client.get(f"/api/trips/{t1_id}/collages").json()] == [
        c2_data["id"]
    ]

    # Deleting trip1 cleans up remaining collage image file too
    assert client.delete(f"/api/trips/{t1_id}").status_code == 204
    assert client.get(c2_data["image_url"]).status_code == 404
