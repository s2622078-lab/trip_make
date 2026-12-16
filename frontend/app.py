"""Streamlit main entry point for ゆる旅プランナー."""

from __future__ import annotations

import base64
import html
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pydeck as pdk
import requests
import streamlit as st

from frontend.api_client import ApiClient, ApiClientError
from frontend.tabs.home import render_home_page
from frontend.tabs.plan import render_plan_page
from frontend.tabs.summary import format_trip_archive_label, render_summary_page
from frontend.tabs.wishlist import render_wishlist_tab

PAGE_HOME = "home"
PAGE_PLAN = "plan"
PAGE_WISHLIST = "wishlist"
PAGE_SUMMARY = "summary"
HOME_ICON_PATH = Path(__file__).resolve().parent / "assets" / "home_icon.png"
VALID_PAGES = {PAGE_HOME, PAGE_PLAN, PAGE_WISHLIST, PAGE_SUMMARY}

st.set_page_config(
    page_title="ゆる旅プランナー | 安さ優先・時間軸なし旅行計画",
    layout="wide",
)

st.markdown(
    """
    <style>
      .trip-hero {
        background: linear-gradient(135deg, #F0FDF4 0%, #EFF6FF 100%);
        border: 1px solid #D1FAE5;
        border-radius: 14px;
        padding: 16px 20px;
        margin-bottom: 14px;
      }
      .trip-hero h2 {
        margin: 0 0 6px 0;
        color: #0F172A;
      }
      .trip-meta {
        color: #334155;
        font-size: 14px;
      }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_data(ttl=3600)
def _geocode_place(place_name: str, token: str) -> tuple[float, float] | None:
    if not place_name.strip():
        return None
    url = f"https://api.mapbox.com/geocoding/v5/mapbox.places/{requests.utils.quote(place_name)}.json"
    res = requests.get(
        url,
        params={"access_token": token, "language": "ja", "limit": 1},
        timeout=10,
    )
    res.raise_for_status()
    features = res.json().get("features", [])
    if not features:
        return None
    lon, lat = features[0]["center"]
    return float(lon), float(lat)


@st.cache_data(ttl=3600)
def _fetch_mapbox_route(
    origin_lonlat: tuple[float, float],
    dest_lonlat: tuple[float, float],
    token: str,
) -> list[list[float]]:
    coords = f"{origin_lonlat[0]},{origin_lonlat[1]};{dest_lonlat[0]},{dest_lonlat[1]}"
    url = f"https://api.mapbox.com/directions/v5/mapbox/driving/{coords}"
    res = requests.get(
        url,
        params={"access_token": token, "geometries": "geojson", "overview": "full"},
        timeout=10,
    )
    res.raise_for_status()
    routes = res.json().get("routes", [])
    if not routes:
        return [list(origin_lonlat), list(dest_lonlat)]
    return routes[0]["geometry"]["coordinates"]


def _render_plan_route_map(trip: dict[str, Any]) -> None:
    """計画ページの下部にMapboxルート地図を表示する."""
    st.divider()
    st.subheader("移動ルートマップ")
    
    token = st.secrets.get("MAPBOX_API_KEY", "")
    if not token:
        st.info("`.streamlit/secrets.toml` に `MAPBOX_API_KEY` を設定するとルート地図が表示されます。")
        return

    origin = (trip.get("origin") or "").strip()
    destination = (trip.get("destination") or "").strip()
    if not origin or not destination:
        st.caption("出発地と目的地を設定すると、ここにルートが表示されます。")
        return

    try:
        start = _geocode_place(origin, token)
        end = _geocode_place(destination, token)
    except requests.RequestException as exc:
        st.warning(f"位置情報の取得に失敗しました: {exc}")
        return

    if not start or not end:
        st.warning(f"「{origin}」または「{destination}」の位置が見つかりませんでした。")
        return

    try:
        path = _fetch_mapbox_route(start, end, token)
    except requests.RequestException:
        path = [list(start), list(end)]

    path_layer = pdk.Layer(
        "PathLayer",
        data=[{"path": path, "name": f"{origin} → {destination}"}],
        get_path="path",
        get_color=[29, 78, 216, 220],
        width_scale=20,
        width_min_pixels=4,
    )
    point_layer = pdk.Layer(
        "ScatterplotLayer",
        data=[
            {"position": list(start), "name": f"出発: {origin}", "color": [16, 185, 129, 255]},
            {"position": list(end), "name": f"到着: {destination}", "color": [239, 68, 68, 255]},
        ],
        get_position="position",
        get_fill_color="color",
        get_radius=800,
        radius_min_pixels=6,
        radius_max_pixels=12,
    )

    view_state = pdk.ViewState(
        longitude=(start[0] + end[0]) / 2,
        latitude=(start[1] + end[1]) / 2,
        zoom=6,
    )
    deck = pdk.Deck(
        layers=[path_layer, point_layer],
        initial_view_state=view_state,
        map_style="mapbox://styles/mapbox/streets-v12",
        api_keys={"mapbox": token},
        tooltip={"text": "{name}"},
    )
    st.pydeck_chart(deck, use_container_width=True)


def _load_home_icon_data_uri() -> str:
    """Return a base64 data URI for the sidebar home icon if present."""
    if not HOME_ICON_PATH.is_file():
        return ""
    encoded = base64.b64encode(HOME_ICON_PATH.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def _render_sidebar_home_button() -> None:
    """Render the clickable home icon button at the top of the sidebar."""
    icon_uri = _load_home_icon_data_uri()
    bg_rule = (
        f'background-image: url("{icon_uri}") !important;'
        "background-repeat: no-repeat !important;"
        "background-position: center !important;"
        "background-size: 24px 24px !important;"
        if icon_uri
        else ""
    )
    st.markdown(
        f"""
        <style>
          .st-key-sidebar_home_btn button {{
            width: 42px !important;
            height: 42px !important;
            min-height: 42px !important;
            padding: 0 !important;
            border: none !important;
            border-radius: 10px !important;
            background-color: transparent !important;
            box-shadow: none !important;
            {bg_rule}
            transition: background-color 0.14s ease, transform 0.12s ease;
          }}
          .st-key-sidebar_home_btn button:hover {{
            background-color: rgba(15, 23, 42, 0.08) !important;
            transform: translateY(-1px);
          }}
          .st-key-sidebar_home_btn button:focus-visible {{
            outline: 2px solid #94A3B8 !important;
            outline-offset: 2px;
          }}
          .st-key-sidebar_home_btn button p {{
            display: none !important;
          }}
        </style>
        """,
        unsafe_allow_html=True,
    )
    if st.button("", key="sidebar_home_btn", help="ホームへ戻る"):
        st.session_state["home_show_trip_edit"] = False
        _navigate_to(PAGE_HOME, clear_summary_trip=True)


def _sync_query_params() -> None:
    page = st.session_state.get("current_page", PAGE_HOME)
    st.query_params["page"] = page
    st.session_state["_last_synced_qp_page"] = page

    trip_id = st.session_state.get("selected_trip_id")
    if trip_id is not None:
        st.query_params["trip"] = str(trip_id)
    else:
        st.query_params.pop("trip", None)

    sum_id = st.session_state.get("summary_editing_trip_id")
    if sum_id is not None:
        st.query_params["summary_trip"] = str(sum_id)
    else:
        st.query_params.pop("summary_trip", None)


def _pull_browser_history_changes() -> None:
    """ブラウザの戻る(←)・進む(→)でURLが変わったときに画面状態を同期する."""
    qp_page = st.query_params.get("page")
    last_qp = st.session_state.get("_last_synced_qp_page")

    if "current_page" not in st.session_state:
        initial = qp_page if qp_page in VALID_PAGES else PAGE_HOME
        st.session_state["current_page"] = initial
        st.session_state["_last_synced_qp_page"] = qp_page
    elif qp_page != last_qp:
        target = qp_page if qp_page in VALID_PAGES else PAGE_HOME
        st.session_state["current_page"] = target
        st.session_state["_last_synced_qp_page"] = qp_page


def _navigate_to(
    page: str,
    *,
    plan_section: str | None = None,
    booking_category: str | None = None,
    summary_trip_id: int | None = None,
    clear_summary_trip: bool = False,
) -> None:
    st.session_state["current_page"] = page
    if plan_section is not None:
        st.session_state["plan_section"] = plan_section
    if booking_category is not None:
        st.session_state["booking_category"] = booking_category
    if clear_summary_trip:
        st.session_state.pop("summary_editing_trip_id", None)
    elif summary_trip_id is not None:
        st.session_state["summary_editing_trip_id"] = summary_trip_id
    _sync_query_params()
    st.rerun()


def _render_back_home_bar(title: str | None = None, key_suffix: str = "sub") -> None:
    col_l, col_r = st.columns([4, 1.2])
    if title:
        col_l.subheader(title)
    if col_r.button("← ホームへ戻る", key=f"back_home_btn_{key_suffix}", use_container_width=True):
        _navigate_to(PAGE_HOME)


def _ensure_default_trip(client: ApiClient) -> dict[str, Any]:
    """旅行データ未作成のまま計画・Wishへ進んだ場合に、デフォルトの旅行データを自動作成する."""
    today = date.today()
    created = client.create_trip(
        {
            "title": "マイゆる旅",
            "origin": "",
            "destination": "",
            "start_window": (today + timedelta(days=14)).isoformat(),
            "end_window": (today + timedelta(days=28)).isoformat(),
            "nights": 2,
            "must_include_date": None,
            "budget": 50000,
        }
    )
    st.session_state["selected_trip_id"] = created["id"]
    _sync_query_params()
    return created


def _render_create_trip_form(client: ApiClient, key_prefix: str) -> None:
    today = date.today()
    with st.form(f"{key_prefix}_trip_form"):
        title = st.text_input("旅行タイトル（未記入でもOK）", placeholder="例: 秋の京都ゆる旅 / 沖縄ライブ遠征")
        c1, c2 = st.columns(2)
        origin = c1.text_input("出発地", placeholder="例: 東京")
        destination = c2.text_input("目的地", placeholder="例: 京都")

        d1, d2 = st.columns(2)
        start_w = d1.date_input("出発可能期間（開始）", value=today + timedelta(days=14))
        end_w = d2.date_input("出発可能期間（終了）", value=today + timedelta(days=28))

        n1, n2 = st.columns(2)
        nights = n1.number_input("泊数", min_value=1, max_value=60, value=2)
        budget = n2.number_input("総予算 (円)", min_value=0, step=5000, value=50000)

        use_must = st.checkbox("絶対にいたい日を指定する（ライブやイベント日など）", value=False)
        must_date = st.date_input("絶対にいたい日", value=today + timedelta(days=18))

        submitted = st.form_submit_button("この条件で旅行を作成する", type="primary", use_container_width=True)
        if submitted:
            if end_w < start_w:
                st.error("終了日は開始日以降にしてください。")
                return
            if use_must and not (start_w <= must_date <= end_w):
                st.error("絶対にいたい日は出発可能期間内に設定してください。")
                return
            auto_title = title.strip() or (
                f"{destination.strip()}ゆる旅" if destination.strip() else "マイゆる旅"
            )
            try:
                created = client.create_trip(
                    {
                        "title": auto_title,
                        "origin": origin.strip(),
                        "destination": destination.strip(),
                        "start_window": start_w.isoformat(),
                        "end_window": end_w.isoformat(),
                        "nights": int(nights),
                        "must_include_date": must_date.isoformat() if use_must else None,
                        "budget": int(budget),
                    }
                )
                st.session_state["selected_trip_id"] = created["id"]
                _sync_query_params()
                st.success("旅行を作成しました！")
                st.rerun()
            except ApiClientError as exc:
                st.error(str(exc))


def _render_trip_hero(trip: dict[str, Any]) -> None:
    route_txt = f"{trip['origin'] or '出発地未定'} → {trip['destination'] or '目的地未定'}"
    if trip["confirmed_start_date"]:
        c_start = date.fromisoformat(trip["confirmed_start_date"])
        c_end = c_start + timedelta(days=int(trip["nights"]))
        date_txt = f"確定日程: {c_start.isoformat()} 〜 {c_end.isoformat()}（{trip['nights']}泊{trip['nights'] + 1}日）"
    else:
        date_txt = f"探索期間: {trip['start_window']} 〜 {trip['end_window']}（{trip['nights']}泊{trip['nights'] + 1}日 / 未確定）"

    status = trip.get("status") or "計画中"
    status_colors = {
        "計画中": ("#DBEAFE", "#1D4ED8"),
        "旅行中": ("#DCFCE7", "#15803D"),
        "完了済み": ("#F1F5F9", "#475569"),
    }
    bg_col, fg_col = status_colors.get(status, ("#DBEAFE", "#1D4ED8"))
    badge_html = (
        f"<span style='background:{bg_col};color:{fg_col};padding:3px 10px;"
        f"border-radius:999px;font-size:13px;font-weight:600;margin-left:10px;"
        f"vertical-align:middle;'>{html.escape(status)}</span>"
    )

    st.markdown(
        f"""
        <div class="trip-hero">
          <h2>{html.escape(trip['title'])}{badge_html}</h2>
          <div class="trip-meta">
            {html.escape(route_txt)} | {html.escape(date_txt)} | 総予算: ¥{trip['budget']:,}
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def main() -> None:
    client = ApiClient()
    _pull_browser_history_changes()

    st.session_state.setdefault("plan_section", "bookings")
    st.session_state.setdefault("booking_category", "transport")
    if st.session_state["current_page"] not in VALID_PAGES:
        st.session_state["current_page"] = PAGE_HOME

    healthy = client.health()
    if not healthy:
        st.error("API未接続 (`./run.sh` または uvicorn を起動してください)")
        st.stop()

    try:
        trips = client.list_trips()
    except ApiClientError as exc:
        st.error(str(exc))
        st.stop()

    trip_map: dict[int, dict[str, Any]] = {t["id"]: t for t in trips}
    qp_trip = st.query_params.get("trip")
    if qp_trip and qp_trip.isdigit() and int(qp_trip) in trip_map:
        st.session_state["selected_trip_id"] = int(qp_trip)
    elif "selected_trip_id" not in st.session_state and trips:
        st.session_state["selected_trip_id"] = trips[0]["id"]

    qp_sum = st.query_params.get("summary_trip")
    if qp_sum and qp_sum.isdigit() and int(qp_sum) in trip_map:
        st.session_state["summary_editing_trip_id"] = int(qp_sum)

    current_id = st.session_state.get("selected_trip_id")
    selected_id: int | None = current_id if current_id in trip_map else None
    if selected_id is None and "trip" in st.query_params:
        st.query_params.pop("trip", None)

    with st.sidebar:
        _render_sidebar_home_button()
        with st.expander("新しい旅行を設定", expanded=False):
            _render_create_trip_form(client, "sidebar")

        st.divider()
        st.markdown("#### これまでの旅行の記録")
        if not trips:
            st.caption("まだ旅行の記録はありません。")
        else:
            status_options = ["計画中", "旅行中", "完了済み"]

            def _on_sidebar_status_change(trip_id: int) -> None:
                new_val = st.session_state[f"sidebar_trip_status_{trip_id}"]
                try:
                    client.update_trip(trip_id, {"status": new_val})
                    st.session_state[f"home_trip_status_{trip_id}"] = new_val
                    st.toast(f"ステータスを「{new_val}」に変更しました。")
                except ApiClientError as exc:
                    st.error(str(exc))

            for t in trips:
                tid = t["id"]
                label = format_trip_archive_label(t)
                t_status = t.get("status") or "計画中"
                if t_status not in status_options:
                    t_status = "計画中"
                is_active = tid == selected_id
                c_btn, c_stat = st.columns([1.7, 1.1])
                if c_btn.button(
                    f"{label}（{t['nights']}泊）",
                    key=f"sidebar_trip_btn_{tid}",
                    type="primary" if is_active else "secondary",
                    use_container_width=True,
                ):
                    st.session_state["selected_trip_id"] = tid
                    _sync_query_params()
                    st.rerun()
                c_stat.selectbox(
                    "状態",
                    options=status_options,
                    index=status_options.index(t_status),
                    key=f"sidebar_trip_status_{tid}",
                    label_visibility="collapsed",
                    on_change=_on_sidebar_status_change,
                    args=(tid,),
                )

    trip = trip_map[selected_id] if selected_id is not None else None
    current_page = st.session_state["current_page"]

    if current_page == PAGE_SUMMARY:
        editing_id = st.session_state.get("summary_editing_trip_id")
        editing_trip = trip_map.get(editing_id) if editing_id is not None else None
        if editing_trip is not None:
            _render_trip_hero(editing_trip)
        render_summary_page(client, trips, on_navigate=_navigate_to)
    elif current_page == PAGE_HOME:
        if trip is not None:
            _render_trip_hero(trip)
        render_home_page(client, trip, trips, on_navigate=_navigate_to)
    elif current_page == PAGE_PLAN:
        if trip is None:
            trip = _ensure_default_trip(client)
        _render_trip_hero(trip)
        render_plan_page(client, trip, on_navigate=_navigate_to)
        _render_plan_route_map(trip)
    elif current_page == PAGE_WISHLIST:
        if trip is None:
            trip = _ensure_default_trip(client)
        _render_trip_hero(trip)
        _render_back_home_bar("Wish", key_suffix="wishlist")
        render_wishlist_tab(client, trip, on_navigate=_navigate_to)


if __name__ == "__main__":
    main()