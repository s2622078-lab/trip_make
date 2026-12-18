"""Home / Dashboard page: trip make header, 計画 & Wish cards, Notion-style まとめ gallery, and borderless Japan map."""

from __future__ import annotations

import base64
import html
from collections import defaultdict
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any, Callable

import streamlit as st
import streamlit.components.v1 as components
from PIL import Image, ImageOps

from frontend.api_client import ApiClient, ApiClientError
from frontend.japan_map import render_japan_map_html
from frontend.tabs.dialogs import open_delete_trip_dialog
from frontend.tabs.plan import _resolve_share_base_url
from frontend.tabs.summary import format_trip_archive_label, format_trip_short_date

_COVER_PALETTES: list[tuple[str, str, str]] = [
    ("linear-gradient(135deg, #E0F2FE 0%, #F1F5F9 100%)", "#0369A1", "#BAE6FD"),
    ("linear-gradient(135deg, #DCFCE7 0%, #F0FDF4 100%)", "#15803D", "#BBF7D0"),
    ("linear-gradient(135deg, #FEF3C7 0%, #FFFBEB 100%)", "#B45309", "#FDE68A"),
    ("linear-gradient(135deg, #EDE9FE 0%, #F5F3FF 100%)", "#6D28D9", "#DDD6FE"),
]

_STATUS_BADGE_COLORS: dict[str, tuple[str, str]] = {
    "計画中": ("#DBEAFE", "#1D4ED8"),
    "旅行中": ("#DCFCE7", "#15803D"),
    "完了済み": ("#F1F5F9", "#475569"),
}


def render_home_header(
    trips: list[dict[str, Any]],
    all_visited: list[dict[str, Any]],
    auth_user: dict[str, Any] | None = None,
) -> None:
    """Render the top-level 'trip make' page header without emojis."""
    visited_codes = {v["region_code"] for v in all_visited}
    account_badge_html = ""
    if auth_user:
        disp = html.escape(
            str(auth_user.get("display_name") or auth_user.get("username") or "")
        )
        account_badge_html = (
            '<span class="tm-header-stat" '
            'style="background:#F0FDF4;border-color:#BBF7D0;color:#166534;">'
            f"アカウント保存ON <strong>{disp}</strong></span>"
        )
    st.markdown(
        f"""
        <style>
          .tm-page-header {{
            display: flex;
            flex-wrap: wrap;
            align-items: flex-end;
            justify-content: space-between;
            gap: 12px;
            padding: 4px 0 16px 0;
            margin-bottom: 18px;
            border-bottom: 1px solid #E2E8F0;
          }}
          .tm-page-title {{
            margin: 0;
            font-size: 2.15rem;
            font-weight: 700;
            letter-spacing: -0.03em;
            line-height: 1.15;
            color: #0F172A;
          }}
          .tm-page-subtitle {{
            margin: 5px 0 0 0;
            font-size: 0.92rem;
            color: #64748B;
          }}
          .tm-page-stats {{
            display: flex;
            align-items: center;
            gap: 8px;
            flex-wrap: wrap;
          }}
          .tm-header-stat {{
            display: inline-flex;
            align-items: center;
            gap: 5px;
            background: #F8FAFC;
            border: 1px solid #E2E8F0;
            border-radius: 999px;
            padding: 4px 12px;
            font-size: 0.82rem;
            color: #475569;
          }}
          .tm-header-stat strong {{
            color: #0F172A;
            font-weight: 700;
          }}
        </style>
        <div class="tm-page-header">
          <div>
            <h1 class="tm-page-title">trip make</h1>
            <p class="tm-page-subtitle">安さ優先・時間軸なしのゆるい旅行計画</p>
          </div>
          <div class="tm-page-stats">
            {account_badge_html}
            <span class="tm-header-stat">旅行 <strong>{len(trips)}</strong>件</span>
            <span class="tm-header-stat">訪問都道府県 <strong>{len(visited_codes)}</strong> / 47</span>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


@st.cache_data
def _load_icon_b64(filename: str) -> str:
    icon_path = Path(__file__).resolve().parent.parent / "assets" / filename
    if not icon_path.is_file():
        return ""
    return base64.b64encode(icon_path.read_bytes()).decode("ascii")


def _build_button_icon_css(key: str, b64: str) -> str:
    if not b64:
        return ""
    return f"""
      .st-key-{key} button {{
        gap: 14px !important;
      }}
      .st-key-{key} button::before {{
        content: "";
        display: inline-block;
        width: 40px;
        height: 40px;
        flex-shrink: 0;
        background-image: url("data:image/png;base64,{b64}");
        background-size: contain;
        background-repeat: no-repeat;
        background-position: center;
      }}
    """


def _inject_home_styles() -> None:
    plan_icon_css = _build_button_icon_css("home_go_plan_btn", _load_icon_b64("目的地アイコン2.png"))
    wish_icon_css = _build_button_icon_css(
        "home_go_wishlist_btn", _load_icon_b64("地図マーカーのアイコン素材2.png")
    )
    st.markdown(
        """
        <style>
          .st-key-home_go_plan_btn button,
          .st-key-home_go_wishlist_btn button {
            min-height: 92px;
            border-radius: 12px;
            padding: 16px 20px;
            background-color: #FFFFFF !important;
            border: 1px solid #E2E8F0 !important;
            border-left: 4px solid #0F766E !important;
            color: #0F172A !important;
            justify-content: flex-start !important;
            text-align: left !important;
            box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
            transition: transform 0.14s ease, box-shadow 0.14s ease, background-color 0.14s ease, border-color 0.14s ease;
          }
          .st-key-home_go_wishlist_btn button {
            border-left-color: #0284C7 !important;
          }
          .st-key-home_go_plan_btn button:hover,
          .st-key-home_go_wishlist_btn button:hover {
            transform: translateY(-2px);
            background-color: #F8FAFC !important;
            border-color: #CBD5E1 !important;
            box-shadow: 0 6px 16px rgba(15, 23, 42, 0.08);
          }
          .st-key-home_go_plan_btn button p,
          .st-key-home_go_wishlist_btn button p {
            font-size: 1.25rem !important;
            font-weight: 700 !important;
            color: #0F172A !important;
            margin: 0;
            line-height: 1.3;
          }
          .st-key-home_go_plan_btn button p::after {
            content: "日程候補・交通と宿の最安検索・1日ごとの動線";
            display: block;
            font-size: 0.82rem;
            font-weight: 400;
            color: #64748B;
            margin-top: 5px;
          }
          .st-key-home_go_wishlist_btn button p::after {
            content: "行きたい場所・グルメ・宿のストックとエリア整理";
            display: block;
            font-size: 0.82rem;
            font-weight: 400;
            color: #64748B;
            margin-top: 5px;
          }
          .tm-section-head {
            display: flex;
            align-items: center;
            gap: 8px;
            margin: 2px 0 4px 0;
          }
          .tm-section-title {
            margin: 0;
            font-size: 1.25rem;
            font-weight: 700;
            color: #0F172A;
            letter-spacing: -0.01em;
          }
          .tm-view-badge {
            display: inline-flex;
            align-items: center;
            background: #F1F5F9;
            color: #475569;
            border-radius: 6px;
            padding: 2px 8px;
            font-size: 0.74rem;
            font-weight: 600;
          }
          .tm-section-rule {
            border: none;
            border-top: 1px solid #E2E8F0;
            margin: 6px 0 14px 0;
          }
          [class*="st-key-notion_card_"] {
            background: #FFFFFF;
            border: 1px solid rgba(15, 23, 42, 0.10);
            border-radius: 10px;
            overflow: hidden;
            box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
            transition: box-shadow 0.15s ease, transform 0.15s ease, border-color 0.15s ease;
            padding-bottom: 10px;
          }
          [class*="st-key-notion_card_"]:hover {
            box-shadow: 0 6px 16px rgba(15, 23, 42, 0.08);
            border-color: rgba(15, 23, 42, 0.20);
            transform: translateY(-1px);
          }
          [class*="st-key-notion_card_"] > div[data-testid="stVerticalBlock"] {
            gap: 0.35rem !important;
          }
          [class*="st-key-notion_card_"] div[data-testid="stHorizontalBlock"] {
            padding: 0 10px;
          }
          .tm-gallery-card-cover {
            height: 112px;
            width: 100%;
            position: relative;
            overflow: hidden;
            display: flex;
            flex-direction: column;
            justify-content: flex-end;
            padding: 10px 12px;
            box-sizing: border-box;
          }
          .tm-gallery-card-cover img {
            position: absolute;
            inset: 0;
            width: 100%;
            height: 100%;
            object-fit: cover;
            display: block;
          }
          .tm-cover-kicker {
            position: relative;
            z-index: 1;
            font-size: 0.72rem;
            font-weight: 600;
            letter-spacing: 0.03em;
            opacity: 0.85;
          }
          .tm-cover-place {
            position: relative;
            z-index: 1;
            font-size: 1.05rem;
            font-weight: 700;
            line-height: 1.25;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
          }
          .tm-cover-photo-pill {
            position: absolute;
            right: 8px;
            bottom: 8px;
            z-index: 2;
            background: rgba(15, 23, 42, 0.72);
            color: #FFFFFF;
            font-size: 0.72rem;
            font-weight: 600;
            padding: 2px 7px;
            border-radius: 999px;
          }
          .tm-sample-pill {
            position: absolute;
            left: 8px;
            top: 8px;
            z-index: 2;
            background: rgba(255, 255, 255, 0.90);
            color: #475569;
            border: 1px solid #CBD5E1;
            font-size: 0.68rem;
            font-weight: 600;
            padding: 1px 7px;
            border-radius: 999px;
          }
          .tm-gallery-card-body {
            padding: 10px 12px 4px 12px;
          }
          .tm-gallery-card-title {
            margin: 0 0 3px 0;
            font-size: 0.98rem;
            font-weight: 700;
            color: #0F172A;
            line-height: 1.3;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
          }
          .tm-gallery-card-sub {
            margin: 0 0 8px 0;
            font-size: 0.78rem;
            color: #64748B;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
          }
          .tm-prop-list {
            display: flex;
            flex-wrap: wrap;
            gap: 5px;
            margin-bottom: 4px;
          }
          .tm-prop {
            display: inline-flex;
            align-items: center;
            border-radius: 5px;
            padding: 2px 7px;
            font-size: 0.73rem;
            font-weight: 500;
            background: #F1F5F9;
            color: #334155;
            line-height: 1.35;
          }
          .tm-sample-card {
            background: #FFFFFF;
            border: 1px dashed #CBD5E1;
            border-radius: 10px;
            overflow: hidden;
            opacity: 0.88;
            padding-bottom: 10px;
          }
          .tm-new-slot-card {
            border: 1.5px dashed #CBD5E1;
            border-radius: 10px;
            background: #F8FAFC;
            min-height: 224px;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            text-align: center;
            padding: 18px 14px;
            color: #64748B;
          }
          .tm-new-slot-plus {
            font-size: 1.4rem;
            font-weight: 600;
            color: #94A3B8;
            margin-bottom: 4px;
          }
          .tm-new-slot-title {
            font-size: 0.88rem;
            font-weight: 600;
            color: #475569;
            margin-bottom: 4px;
          }
          .tm-new-slot-desc {
            font-size: 0.76rem;
            color: #94A3B8;
            line-height: 1.45;
          }
        </style>
        """,
        unsafe_allow_html=True,
    )
    if plan_icon_css or wish_icon_css:
        st.markdown(f"<style>{plan_icon_css}{wish_icon_css}</style>", unsafe_allow_html=True)


@st.cache_data(ttl=300, show_spinner=False)
def _cached_thumbnail_data_uri(_client: ApiClient, image_url: str, filename: str) -> str | None:
    """Fetch photo bytes once, downscale to a lightweight JPEG thumbnail, and cache."""
    try:
        raw = _client.fetch_photo_bytes(image_url)
    except ApiClientError:
        return None
    if not raw:
        return None
    try:
        with Image.open(BytesIO(raw)) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            elif img.mode == "L":
                img = img.convert("RGB")
            img.thumbnail((480, 360))
            buf = BytesIO()
            img.save(buf, format="JPEG", quality=75, optimize=True)
            encoded = base64.b64encode(buf.getvalue()).decode("ascii")
            return f"data:image/jpeg;base64,{encoded}"
    except Exception:
        fname = filename.lower()
        mime = "image/png" if fname.endswith(".png") else ("image/webp" if fname.endswith(".webp") else "image/jpeg")
        encoded = base64.b64encode(raw).decode("ascii")
        return f"data:{mime};base64,{encoded}"


def _photo_data_uri(client: ApiClient, photo: dict[str, Any]) -> str | None:
    """Return a cached lightweight thumbnail data URI for card cover rendering."""
    return _cached_thumbnail_data_uri(
        client,
        photo["image_url"],
        photo.get("original_filename") or "",
    )


def _build_gallery_card_html(
    trip: dict[str, Any],
    *,
    cover_idx: int,
    cover_uri: str | None,
    photo_count: int,
    visited_names: list[str],
    is_sample: bool = False,
) -> str:
    label = format_trip_archive_label(trip)
    place = (trip.get("destination") or "").strip()
    title = (trip.get("title") or "").strip()
    nights = int(trip.get("nights", 1))
    budget = int(trip.get("budget", 0))
    status = trip.get("status") or "計画中"
    st_bg, st_fg = _STATUS_BADGE_COLORS.get(status, ("#DBEAFE", "#1D4ED8"))

    bg_grad, fg_col, border_col = _COVER_PALETTES[cover_idx % len(_COVER_PALETTES)]
    date_short = format_trip_short_date(trip)
    cover_title = place or title or "Travel Note"

    if cover_uri is not None:
        cover_inner = (
            f'<img src="{cover_uri}" alt="{html.escape(label)}" />'
            f'<span class="tm-cover-photo-pill">{photo_count}枚</span>'
        )
        cover_style = "background: #E2E8F0;"
    else:
        sample_pill = '<span class="tm-sample-pill">サンプル</span>' if is_sample else ""
        cover_inner = (
            f"{sample_pill}"
            f'<div class="tm-cover-kicker" style="color:{fg_col};">{html.escape(date_short)}</div>'
            f'<div class="tm-cover-place" style="color:{fg_col};">{html.escape(cover_title)}</div>'
        )
        cover_style = f"background: {bg_grad}; border-bottom: 1px solid {border_col};"

    sub_text = (
        f"{title} ・ {nights}泊{nights + 1}日"
        if place and title and title != place
        else f"{nights}泊{nights + 1}日"
    )
    visited_txt = "・".join(visited_names[:2]) if visited_names else "地域未記録"
    if len(visited_names) > 2:
        visited_txt += f" ほか{len(visited_names) - 2}"

    return (
        f'<div class="tm-gallery-card-cover" style="{cover_style}">{cover_inner}</div>'
        f'<div class="tm-gallery-card-body">'
        f'<div class="tm-gallery-card-title">{html.escape(label)}</div>'
        f'<div class="tm-gallery-card-sub">{html.escape(sub_text)}</div>'
        f'<div class="tm-prop-list">'
        f'<span class="tm-prop" style="background:{st_bg};color:{st_fg};font-weight:600;">{html.escape(status)}</span>'
        f'<span class="tm-prop">¥{budget:,}</span>'
        f'<span class="tm-prop">写真 {photo_count}枚</span>'
        f'<span class="tm-prop">{html.escape(visited_txt)}</span>'
        f"</div>"
        f"</div>"
    )


def _render_summary_and_map_section(
    client: ApiClient,
    trip: dict[str, Any] | None,
    trips: list[dict[str, Any]],
    bookings: list[dict[str, Any]],
    photos: list[dict[str, Any]],
    summary: dict[str, Any] | None,
    prefectures: list[dict[str, Any]],
    all_visited: list[dict[str, Any]],
    trip_visited: list[dict[str, Any]],
    on_navigate: Callable[..., None],
) -> None:
    col_sum, col_map = st.columns([1.25, 1.0], gap="large")

    with col_sum:
        h_left, h_right = st.columns([2.4, 1.4])
        with h_left:
            st.markdown(
                '<div class="tm-section-head">'
                '<h3 class="tm-section-title">まとめ</h3>'
                '<span class="tm-view-badge">ギャラリー</span>'
                "</div>",
                unsafe_allow_html=True,
            )
        with h_right:
            if st.button(
                "まとめ一覧へ →",
                key="home_go_summary_btn",
                type="primary",
                use_container_width=True,
            ):
                on_navigate("summary", clear_summary_trip=True)

        st.markdown('<hr class="tm-section-rule" />', unsafe_allow_html=True)

        if not trips:
            sample_trips = [
                (
                    {
                        "id": -1,
                        "title": "角島・秋吉台ドライブ",
                        "destination": "山口",
                        "start_window": "2026-09-03",
                        "confirmed_start_date": "2026-09-03",
                        "nights": 2,
                        "budget": 35000,
                        "status": "完了済み",
                    },
                    ["山口県"],
                    6,
                ),
                (
                    {
                        "id": -2,
                        "title": "秋の京都ゆる旅",
                        "destination": "京都",
                        "start_window": "2026-10-14",
                        "confirmed_start_date": None,
                        "nights": 1,
                        "budget": 28000,
                        "status": "計画中",
                    },
                    ["京都府"],
                    0,
                ),
            ]
            s_cols = st.columns(2, gap="medium")
            for idx, (s_trip, s_regions, s_photos) in enumerate(sample_trips):
                with s_cols[idx]:
                    card_inner = _build_gallery_card_html(
                        s_trip,
                        cover_idx=idx,
                        cover_uri=None,
                        photo_count=s_photos,
                        visited_names=s_regions,
                        is_sample=True,
                    )
                    st.markdown(
                        f'<div class="tm-sample-card">{card_inner}</div>',
                        unsafe_allow_html=True,
                    )
            st.caption("旅行を作成すると、このように写真や訪問地域つきのまとめカードが並びます。")
        else:
            regions_by_trip: dict[int, list[str]] = defaultdict(list)
            for vr in all_visited:
                if vr.get("trip_id") is not None:
                    regions_by_trip[vr["trip_id"]].append(vr["region_name"])

            shown_trips = trips[:4]
            cols = st.columns(2, gap="medium")
            for idx, t in enumerate(shown_trips):
                tid = t["id"]
                try:
                    t_photos = client.list_photos(tid)
                except ApiClientError:
                    t_photos = []
                header_photo = (
                    next((p for p in t_photos if p["id"] == t.get("header_photo_id")), None)
                    if t.get("header_photo_id")
                    else None
                )
                cover_photo = header_photo or (t_photos[0] if t_photos else None)
                cover_uri = _photo_data_uri(client, cover_photo) if cover_photo else None
                visited_names = list(dict.fromkeys(regions_by_trip.get(tid, [])))

                with cols[idx % 2]:
                    with st.container(key=f"notion_card_{tid}"):
                        card_html = _build_gallery_card_html(
                            t,
                            cover_idx=idx,
                            cover_uri=cover_uri,
                            photo_count=len(t_photos),
                            visited_names=visited_names,
                        )
                        st.markdown(card_html, unsafe_allow_html=True)
                        b_edit, b_del = st.columns(2, gap="small")
                        if b_edit.button(
                            "編集",
                            key=f"home_summary_edit_{tid}",
                            use_container_width=True,
                        ):
                            on_navigate("summary", summary_trip_id=tid)
                        if b_del.button(
                            "削除",
                            key=f"home_trip_delete_{tid}",
                            use_container_width=True,
                        ):
                            open_delete_trip_dialog(client, t, on_deleted=st.rerun)

            if len(shown_trips) % 2 == 1:
                with cols[1]:
                    st.markdown(
                        """
                        <div class="tm-new-slot-card">
                          <div class="tm-new-slot-plus">+</div>
                          <div class="tm-new-slot-title">新しい旅行を追加</div>
                          <div class="tm-new-slot-desc">上の「新しい旅行を作る」または左のメニューから作成できます</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

            if len(trips) > 4:
                st.caption(f"ほか {len(trips) - 4} 件の旅行があります（「まとめ一覧へ →」からすべて表示）")

            if trip is not None and summary is not None:
                st.markdown('<hr class="tm-section-rule" />', unsafe_allow_html=True)
                budget = summary["budget"]
                total_est = summary["total_estimated"]
                remaining = summary["remaining"]
                trip_codes = {v["region_code"] for v in trip_visited}

                m1, m2, m3, m4 = st.columns(4)
                m1.metric("概算合計", f"¥{total_est:,}")
                m2.metric("残り予算", f"¥{remaining:,}")
                m3.metric("予約 / 写真", f"{len(bookings)}件 / {len(photos)}枚")
                m4.metric("訪問地域", f"{len(trip_codes)} / 47")

                if budget > 0:
                    ratio = min(1.0, total_est / budget)
                    st.progress(ratio, text=f"予算消化率: {round(total_est / budget * 100)}%（予算 ¥{budget:,}）")

    with col_map:
        st.markdown(
            '<div class="tm-section-head">'
            '<h3 class="tm-section-title">白地図</h3>'
            '<span class="tm-view-badge">47都道府県</span>'
            "</div>",
            unsafe_allow_html=True,
        )
        st.markdown('<hr class="tm-section-rule" />', unsafe_allow_html=True)
        _render_home_japan_map_fragment(
            trip_id=trip["id"] if trip is not None else None,
            all_visited=all_visited,
            trip_visited=trip_visited,
            prefectures=prefectures,
        )


@st.fragment
def _render_home_japan_map_fragment(
    *,
    trip_id: int | None,
    all_visited: list[dict[str, Any]],
    trip_visited: list[dict[str, Any]],
    prefectures: list[dict[str, Any]],
) -> None:
    """Partial-rerun fragment for toggling Japan map scope without reloading the Home page."""
    if trip_id is not None:
        scope = st.radio(
            "表示範囲",
            ["全旅行の累計", "この旅行のみ"],
            horizontal=True,
            label_visibility="collapsed",
            key=f"home_map_scope_{trip_id}",
        )
        shown_visited = all_visited if scope == "全旅行の累計" else trip_visited
    else:
        shown_visited = all_visited

    map_html = render_japan_map_html(
        shown_visited,
        prefectures,
        compact=True,
        borderless=True,
    )
    components.html(map_html, height=480, scrolling=False)


def _render_trip_edit_panel(client: ApiClient, trip: dict[str, Any]) -> None:
    """Render an inline trip settings editor toggled by the Home edit button."""
    trip_id = trip["id"]
    with st.container(border=True):
        st.markdown(f"**「{trip['title']}」の編集**")
        with st.form(f"home_edit_trip_form_{trip_id}"):
            title = st.text_input("旅行タイトル*", value=trip["title"], key=f"home_ed_title_{trip_id}")
            c1, c2 = st.columns(2)
            origin = c1.text_input("出発地", value=trip["origin"], key=f"home_ed_origin_{trip_id}")
            destination = c2.text_input(
                "目的地", value=trip["destination"], key=f"home_ed_dest_{trip_id}"
            )

            d1, d2 = st.columns(2)
            start_w = d1.date_input(
                "出発可能期間（開始）",
                value=date.fromisoformat(trip["start_window"]),
                key=f"home_ed_start_{trip_id}",
            )
            end_w = d2.date_input(
                "出発可能期間（終了）",
                value=date.fromisoformat(trip["end_window"]),
                key=f"home_ed_end_{trip_id}",
            )

            n1, n2 = st.columns(2)
            nights = n1.number_input(
                "泊数",
                min_value=1,
                max_value=60,
                value=int(trip["nights"]),
                key=f"home_ed_nights_{trip_id}",
            )
            budget = n2.number_input(
                "総予算 (円)",
                min_value=0,
                step=5000,
                value=int(trip["budget"]),
                key=f"home_ed_budget_{trip_id}",
            )

            use_must = st.checkbox(
                "絶対にいたい日を指定する",
                value=trip["must_include_date"] is not None,
                key=f"home_ed_use_must_{trip_id}",
            )
            must_default = (
                date.fromisoformat(trip["must_include_date"])
                if trip["must_include_date"]
                else start_w
            )
            must_date = st.date_input(
                "絶対にいたい日", value=must_default, key=f"home_ed_must_{trip_id}"
            )

            b_save, b_close = st.columns(2)
            saved = b_save.form_submit_button("保存する", type="primary", use_container_width=True)
            closed = b_close.form_submit_button("閉じる", use_container_width=True)

            if closed:
                st.session_state["home_show_trip_edit"] = False
                st.rerun()

            if saved:
                if not title.strip():
                    st.error("旅行タイトルを入力してください。")
                elif end_w < start_w:
                    st.error("終了日は開始日以降にしてください。")
                elif use_must and not (start_w <= must_date <= end_w):
                    st.error("絶対にいたい日は出発可能期間内に設定してください。")
                else:
                    try:
                        client.update_trip(
                            trip_id,
                            {
                                "title": title.strip(),
                                "origin": origin.strip(),
                                "destination": destination.strip(),
                                "start_window": start_w.isoformat(),
                                "end_window": end_w.isoformat(),
                                "nights": int(nights),
                                "must_include_date": must_date.isoformat() if use_must else None,
                                "clear_must_include_date": not use_must,
                                "budget": int(budget),
                            },
                        )
                        st.session_state["home_show_trip_edit"] = False
                        st.toast("旅行情報を更新しました。")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))


def render_home_page(
    client: ApiClient,
    trip: dict[str, Any] | None,
    trips: list[dict[str, Any]],
    on_navigate: Callable[..., None],
    all_visited: list[dict[str, Any]] | None = None,
) -> None:
    """Render the top-level Home dashboard page."""
    if trip is not None:
        status_options = ["計画中", "旅行中", "完了済み"]
        cur_status = trip.get("status") or "計画中"
        if cur_status not in status_options:
            cur_status = "計画中"

        def _on_home_status_change(trip_id: int) -> None:
            new_val = st.session_state[f"home_trip_status_{trip_id}"]
            try:
                client.update_trip(trip_id, {"status": new_val})
                st.session_state[f"sidebar_trip_status_{trip_id}"] = new_val
                st.toast(f"ステータスを「{new_val}」に変更しました。")
            except ApiClientError as exc:
                st.error(str(exc))

        if cur_status == "完了済み":
            _, status_col, clear_col, edit_col, del_col = st.columns([1.0, 1.3, 0.6, 1.0, 1.0])
            if clear_col.button(
                "閉じる",
                key="home_clear_completed_trip_btn",
                use_container_width=True,
            ):
                st.session_state.pop("selected_trip_id", None)
                st.session_state["_cleared_active_trip"] = True
                st.query_params.pop("trip", None)
                st.query_params.pop("share", None)
                st.session_state["home_show_trip_edit"] = False
                st.rerun()
        else:
            _, status_col, new_col, edit_col, del_col = st.columns([0.8, 1.3, 1.4, 1.0, 1.0])
            if new_col.button(
                "新しい旅行を設定",
                key="home_new_trip_btn",
                use_container_width=True,
            ):
                st.session_state.pop("selected_trip_id", None)
                st.session_state["_cleared_active_trip"] = True
                st.query_params.pop("trip", None)
                st.query_params.pop("share", None)
                st.session_state["home_show_trip_edit"] = False
                st.rerun()
        status_col.selectbox(
            "旅行ステータス",
            options=status_options,
            index=status_options.index(cur_status),
            key=f"home_trip_status_{trip['id']}",
            label_visibility="collapsed",
            on_change=_on_home_status_change,
            args=(trip["id"],),
        )

        if edit_col.button(
            "旅行を編集",
            key="home_edit_trip_btn",
            use_container_width=True,
        ):
            st.session_state["home_show_trip_edit"] = not st.session_state.get(
                "home_show_trip_edit", False
            )
            st.rerun()

        if del_col.button(
            "旅行を削除",
            key="home_delete_active_trip_btn",
            use_container_width=True,
        ):
            def _after_active_del() -> None:
                st.session_state["home_show_trip_edit"] = False
                st.rerun()

            open_delete_trip_dialog(client, trip, on_deleted=_after_active_del)

        if st.session_state.get("home_show_trip_edit", False):
            _render_trip_edit_panel(client, trip)

        if not st.session_state.get("auth_user"):
            components.html(
                """
                <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;
                            background:#FFFBEB;border:1px solid #FDE68A;border-radius:10px;
                            padding:8px 14px;font-family:-apple-system,BlinkMacSystemFont,'Hiragino Sans','Noto Sans JP',sans-serif;">
                  <div style="min-width:0;flex:1;">
                    <span style="font-size:13px;font-weight:700;color:#92400E;">未ログイン中: ログインして保存するか、このURLをコピーして控えてください</span>
                    <span style="font-size:12px;color:#78350F;margin-left:8px;">アカウント登録・ログインをするとURLを控えなくても自動保存されます。</span>
                  </div>
                  <button id="copy-btn" onclick="navigator.clipboard.writeText(window.parent.location.href).then(() => {
                    const b = document.getElementById('copy-btn');
                    b.textContent = 'コピーしました！';
                    b.style.background = '#15803D';
                    setTimeout(() => { b.textContent = 'URLをワンタッチコピー'; b.style.background = '#B45309'; }, 2000);
                  })"
                  style="flex-shrink:0;background:#B45309;color:#FFFFFF;border:none;border-radius:8px;
                         padding:7px 14px;font-size:12.5px;font-weight:600;cursor:pointer;">
                    URLをワンタッチコピー
                  </button>
                </div>
                """,
                height=54,
                scrolling=False,
            )

    _inject_home_styles()

    try:
        prefectures = client.list_prefectures()
        if all_visited is None:
            all_visited = client.list_visited_regions()
        if trip is not None:
            trip_id = trip["id"]
            bookings = client.list_bookings(trip_id)
            photos = client.list_photos(trip_id)
            wish_items = client.list_wish_items(trip_id)
            summary = client.get_summary(trip_id)
            trip_visited = client.list_visited_regions(trip_id=trip_id)
        else:
            bookings = []
            photos = []
            wish_items = []
            summary = None
            trip_visited = []
    except ApiClientError as exc:
        st.error(str(exc))
        return

    col_plan, col_wish = st.columns(2, gap="medium")
    with col_plan:
        if st.button(
            "計画",
            key="home_go_plan_btn",
            type="secondary",
            use_container_width=True,
        ):
            on_navigate("plan")
        if trip is not None and summary is not None:
            st.caption(f"予約 {len(bookings)}件 ・ 概算合計 ¥{summary['total_estimated']:,}")

    with col_wish:
        if st.button(
            "Wish",
            key="home_go_wishlist_btn",
            type="secondary",
            use_container_width=True,
        ):
            on_navigate("wishlist")
        if trip is not None:
            st.caption(f"登録スポット {len(wish_items)}件")

    st.markdown("<div style='height: 12px;'></div>", unsafe_allow_html=True)

    _render_summary_and_map_section(
        client=client,
        trip=trip,
        trips=trips,
        bookings=bookings,
        photos=photos,
        summary=summary,
        prefectures=prefectures,
        all_visited=all_visited,
        trip_visited=trip_visited,
        on_navigate=on_navigate,
    )
