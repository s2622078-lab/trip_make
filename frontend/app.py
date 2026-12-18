"""Streamlit main entry point for ゆる旅プランナー."""

from __future__ import annotations

import base64
import html
import json
import math
import os
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

import pydeck as pdk
import requests
import streamlit as st
import streamlit.components.v1 as components

try:
    import extra_streamlit_components as stx
except ImportError:  # pragma: no cover
    stx = None
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import streamlit as st  # noqa: E402

from frontend.api_client import (  # noqa: E402
    ApiClient,
    ApiClientError,
    extract_share_id_from_input,
)
from frontend.tabs.dialogs import (  # noqa: E402
    open_auth_dialog,
    open_delete_account_dialog,
    open_photo_preview_dialog,
)
from frontend.tabs.itinerary import (  # noqa: E402
    _SPOT_SORT_ORDER,
    parse_spot_slot_memo,
)
from frontend.tabs.home import (  # noqa: E402
    _photo_data_uri,
    render_home_header,
    render_home_page,
)
from frontend.tabs.plan import render_plan_page  # noqa: E402
from frontend.tabs.summary import format_trip_archive_label, render_summary_page  # noqa: E402
from frontend.tabs.wishlist import render_wishlist_tab  # noqa: E402

PAGE_HOME = "home"
PAGE_PLAN = "plan"
PAGE_WISHLIST = "wishlist"
PAGE_SUMMARY = "summary"
HOME_ICON_PATH = Path(__file__).resolve().parent / "assets" / "home_icon.png"
VALID_PAGES = {PAGE_HOME, PAGE_PLAN, PAGE_WISHLIST, PAGE_SUMMARY}

# 日別スポットマップで使う日ごとの色 (RGB)
DAY_COLORS = [
    [29, 78, 216],
    [239, 68, 68],
    [16, 185, 129],
    [245, 158, 11],
    [139, 92, 246],
    [236, 72, 153],
    [20, 184, 166],
]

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
def _geocode_place(
    place_name: str,
    token: str,
    proximity: tuple[float, float] | None = None,
) -> tuple[float, float] | None:
    """地名を (lon, lat) に変換する. proximity を渡すとその近くの候補を優先する."""
    if not place_name.strip():
        return None
    url = f"https://api.mapbox.com/geocoding/v5/mapbox.places/{requests.utils.quote(place_name)}.json"
    params: dict[str, Any] = {"access_token": token, "language": "ja", "limit": 1}
    if proximity:
        params["proximity"] = f"{proximity[0]},{proximity[1]}"
    res = requests.get(url, params=params, timeout=10)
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


def _trip_days(trip: dict[str, Any]) -> list[date]:
    """旅行の各日付 (泊数+1日分) を返す."""
    start_raw = trip.get("confirmed_start_date") or trip["start_window"]
    start = date.fromisoformat(start_raw)
    return [start + timedelta(days=i) for i in range(int(trip["nights"]) + 1)]


def _fit_view_state(points: list[list[float]]) -> pdk.ViewState:
    """点の範囲から中心とズームを計算する(1点だけでも動く)."""
    lons = [p[0] for p in points]
    lats = [p[1] for p in points]
    center_lon = (min(lons) + max(lons)) / 2
    center_lat = (min(lats) + max(lats)) / 2
    span = max(max(lons) - min(lons), max(lats) - min(lats))
    if span < 0.005:
        zoom = 14.0
    else:
        zoom = max(2.0, min(14.0, math.log2(360 / span) - 1.2))
    return pdk.ViewState(longitude=center_lon, latitude=center_lat, zoom=zoom)


def _haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """(lon, lat) 2点間の直線距離 (km)."""
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 6371.0 * 2 * math.asin(math.sqrt(h))


@st.cache_data(ttl=3600)
def _geocode_spot_mapbox(
    query: str,
    token: str,
    bias: tuple[float, float] | None = None,
    max_km: float = 300.0,
) -> tuple[float, float] | None:
    """Mapboxで観光スポットを検索する. 日本に絞り、目的地から遠すぎる候補は除外する."""
    if not query.strip():
        return None
    url = f"https://api.mapbox.com/geocoding/v5/mapbox.places/{requests.utils.quote(query)}.json"
    params: dict[str, Any] = {
        "access_token": token,
        "language": "ja",
        "country": "jp",
        "limit": 5,
        "types": "poi,address,place,locality,neighborhood",
    }
    if bias:
        params["proximity"] = f"{bias[0]},{bias[1]}"
    res = requests.get(url, params=params, timeout=10)
    res.raise_for_status()
    features = res.json().get("features", [])

    candidates: list[tuple[tuple[float, float], str]] = []
    for f in features:
        lon, lat = f["center"]
        pos = (float(lon), float(lat))
        if bias and _haversine_km(bias, pos) > max_km:
            continue
        candidates.append((pos, f"{f.get('text', '')} {f.get('place_name', '')}"))
    if not candidates:
        return None

    # 検索語の先頭(施設名)が結果の名前に含まれるものを優先。同順位ならMapboxの順位のまま
    head = query.split()[0]
    candidates.sort(key=lambda c: 0 if head in c[1] else 1)
    return candidates[0][0]


@st.cache_data(ttl=3600)
def _geocode_spot_google(
    query: str,
    api_key: str,
    bias: tuple[float, float] | None = None,
) -> tuple[float, float] | None:
    """Google Places (New) のテキスト検索で施設を探す."""
    if not query.strip():
        return None
    body: dict[str, Any] = {"textQuery": query, "languageCode": "ja", "regionCode": "JP", "pageSize": 1}
    if bias:
        body["locationBias"] = {
            "circle": {
                "center": {"latitude": bias[1], "longitude": bias[0]},
                "radius": 50000.0,
            }
        }
    res = requests.post(
        "https://places.googleapis.com/v1/places:searchText",
        json=body,
        headers={
            "X-Goog-Api-Key": api_key,
            "X-Goog-FieldMask": "places.location,places.displayName",
        },
        timeout=10,
    )
    res.raise_for_status()
    places = res.json().get("places", [])
    if not places:
        return None
    loc = places[0]["location"]
    return float(loc["longitude"]), float(loc["latitude"])


def _locate_spot(
    query: str,
    token: str,
    bias: tuple[float, float] | None,
    google_key: str,
) -> tuple[float, float] | None:
    """Googleキーがあれば先に使い、見つからなければMapboxで探す."""
    if google_key:
        try:
            pos = _geocode_spot_google(query, google_key, bias)
            if pos:
                return pos
        except requests.RequestException:
            pass
    return _geocode_spot_mapbox(query, token, bias)


def _spot_search_query(item: dict[str, Any], dest: str) -> str:
    """Wish項目の名前+エリア(なければ目的地)から検索語を作る."""
    name = (item.get("name") or "").strip()
    hint = (item.get("area") or "").strip() or dest
    if hint and hint not in name:
        return f"{name} {hint}"
    return name


def _render_plan_route_map(trip: dict[str, Any]) -> None:
    """計画ページに移動ルート地図（Mapbox Geocoding + Directions）を表示する."""
    st.divider()
    st.subheader("移動ルートマップ（Mapbox）")

    token = (st.secrets.get("MAPBOX_API_KEY", "") or os.environ.get("MAPBOX_API_KEY", "")).strip()
    if not token:
        st.info("Streamlit Community Cloud の Secrets（または環境変数）に `MAPBOX_API_KEY` を設定すると移動ルート地図が表示されます。")
        return

    fs = trip.get("flight_search_results") if isinstance(trip.get("flight_search_results"), dict) else {}
    origin = (fs.get("transit_origin") or trip.get("origin") or "").strip()
    destination = (fs.get("transit_destination") or trip.get("destination") or "").strip()
    if not origin or not destination:
        st.caption("出発地と目的地を設定すると、ここに移動ルート地図が表示されます。")
        return

    try:
        start = _geocode_place(origin, token)
        end = _geocode_place(destination, token)
    except requests.RequestException as exc:
        st.warning(f"Mapbox位置情報の取得に失敗しました: {exc}")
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
    view_state = _fit_view_state([list(start), list(end)])
    deck = pdk.Deck(
        layers=[path_layer, point_layer],
        initial_view_state=view_state,
        map_style="mapbox://styles/mapbox/streets-v12",
        api_keys={"mapbox": token},
        tooltip={"text": "{name}"},
    )
    st.pydeck_chart(deck, use_container_width=True)


def _render_day_spots_map(client: ApiClient, trip: dict[str, Any]) -> None:
    """ゆるいボードの「行きたい場所・やること」を日ごとに色分けして地図にプロットする."""
    st.divider()
    st.subheader("日別 行きたい場所マップ")
    st.caption("上のボードの「行きたい場所・やること」に入れた場所が、日ごとに自動で地図に出ます。")

    token = (st.secrets.get("MAPBOX_API_KEY", "") or os.environ.get("MAPBOX_API_KEY", "")).strip()
    if not token:
        st.info("Streamlit Community Cloud の Secrets（または環境変数）に `MAPBOX_API_KEY` を設定すると地図が表示されます。")
        return
    google_key = (st.secrets.get("GOOGLE_MAPS_API_KEY", "") or os.environ.get("GOOGLE_MAPS_API_KEY", "")).strip()

    try:
        wish_items = client.list_wish_items(trip["id"])
    except ApiClientError as exc:
        st.warning(f"行きたい場所の取得に失敗しました: {exc}")
        return

    days = _trip_days(trip)
    labels = [f"{i + 1}日目 ({d.month}/{d.day})" for i, d in enumerate(days)]

    # 日ごとに「場所」「体験」を集め、午前→午後→夜→指定なしの順に並べる
    by_day: dict[int, list[dict[str, Any]]] = {}
    for w in wish_items:
        day_no = w.get("assigned_day")
        if w.get("category") not in ("場所", "体験"):
            continue
        if not isinstance(day_no, int) or not (1 <= day_no <= len(days)):
            continue
        by_day.setdefault(day_no, []).append(w)
    for items in by_day.values():
        items.sort(
            key=lambda w: (
                _SPOT_SORT_ORDER.get(parse_spot_slot_memo(w.get("memo"))[0], 3),
                w["id"],
            )
        )

    if not by_day:
        st.caption("ボードの「行きたい場所・やること」に場所を追加すると、ここに地図が表示されます。")
        return

    # --- 表示する日の選択（場所がある日だけ）---
    active_days = sorted(by_day)
    options = ["すべての日"] + [labels[d - 1] for d in active_days]
    choice = st.radio("表示する日", options, horizontal=True, key=f"spot_view_{trip['id']}")
    if choice == "すべての日":
        target_days = active_days
    else:
        target_days = [active_days[options.index(choice) - 1]]

    # 目的地を基準に検索精度を上げる
    bias = None
    dest = (trip.get("destination") or "").strip()
    if dest:
        try:
            bias = _geocode_place(dest, token)
        except requests.RequestException:
            bias = None

    path_data: list[dict[str, Any]] = []
    point_data: list[dict[str, Any]] = []
    text_data: list[dict[str, Any]] = []
    all_points: list[list[float]] = []

    for day_no in target_days:
        label = labels[day_no - 1]
        color = DAY_COLORS[(day_no - 1) % len(DAY_COLORS)]
        coords: list[tuple[float, float]] = []
        for order, item in enumerate(by_day[day_no], start=1):
            query = _spot_search_query(item, dest)
            try:
                pos = _locate_spot(query, token, bias, google_key)
            except requests.RequestException as exc:
                st.warning(f"「{item['name']}」の取得に失敗しました: {exc}")
                continue
            if not pos:
                st.warning(f"「{item['name']}」が見つかりませんでした（{label}）。正式名称やエリアを入れると見つかりやすくなります。")
                continue
            slot, _ = parse_spot_slot_memo(item.get("memo"))
            slot_txt = f"[{slot}] " if slot != "指定なし" else ""
            coords.append(pos)
            all_points.append(list(pos))
            point_data.append(
                {
                    "position": list(pos),
                    "name": f"{label} {order}. {slot_txt}{item['name']}",
                    "color": color + [255],
                }
            )
            text_data.append({"position": list(pos), "label": str(order)})

        # 隣り合うスポット同士をMapboxルートでつなぐ
        full_path: list[list[float]] = []
        for p, q in zip(coords, coords[1:]):
            try:
                full_path.extend(_fetch_mapbox_route(p, q, token))
            except requests.RequestException:
                full_path.extend([list(p), list(q)])
        if len(full_path) >= 2:
            path_data.append({"path": full_path, "name": label, "color": color + [200]})

    if not all_points:
        return

    layers = [
        pdk.Layer(
            "PathLayer",
            data=path_data,
            get_path="path",
            get_color="color",
            width_min_pixels=4,
        ),
        pdk.Layer(
            "ScatterplotLayer",
            data=point_data,
            get_position="position",
            get_fill_color="color",
            get_radius=300,
            radius_min_pixels=10,
            radius_max_pixels=18,
        ),
        pdk.Layer(
            "TextLayer",
            data=text_data,
            get_position="position",
            get_text="label",
            get_size=14,
            get_color=[255, 255, 255, 255],
            character_set="auto",
        ),
    ]
    deck = pdk.Deck(
        layers=layers,
        initial_view_state=_fit_view_state(all_points),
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


def _is_isolated_session_mode(is_cloud_mode: bool) -> bool:
    """Enforce per-browser trip isolation everywhere except legacy non-cloud pytest runs."""
    if is_cloud_mode:
        return True
    forced = os.environ.get("TRIP_MAKE_ISOLATED_SESSIONS", "").strip().lower()
    if forced in ("1", "true", "yes"):
        return True
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    return True


_VALID_SHARE_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")
COOKIE_EXPIRE_DAYS = 30


def _get_cookie_manager() -> Any | None:
    """Initialize extra-streamlit-components CookieManager (skipped in default pytest runs)."""
    if stx is None:
        return None
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get(
        "TRIP_MAKE_ENABLE_COOKIE_MANAGER"
    ):
        return None
    try:
        return stx.CookieManager(key="tm_cookie_manager")
    except Exception:
        return None


def _read_cookie(name: str, cookie_manager: Any | None = None) -> str:
    """Read a cookie from CookieManager first, falling back to st.context.cookies."""
    if cookie_manager is not None:
        try:
            val = cookie_manager.get(name)
            if isinstance(val, str) and val.strip():
                return unquote(val.strip())
        except Exception:
            pass
    try:
        cookies = getattr(st.context, "cookies", None)
        if cookies is not None:
            val = cookies.get(name, "")
            if isinstance(val, str) and val.strip():
                return unquote(val.strip())
    except Exception:
        pass
    return ""


def _parse_share_codes_csv(raw: str) -> list[str]:
    codes: list[str] = []
    for part in raw.split(","):
        clean = part.strip().upper()
        if clean and _VALID_SHARE_CODE_RE.match(clean) and clean not in codes:
            codes.append(clean)
    return codes


def _emit_fallback_cookie_js(cookies_to_write: dict[str, tuple[str, int]]) -> None:
    """Fallback same-origin parent document.cookie writer when extra-streamlit-components is absent."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    statements: list[str] = []
    for cname, (cval, max_age) in cookies_to_write.items():
        encoded = quote(cval, safe="")
        statements.append(
            f"window.parent.document.cookie = {json.dumps(f'{cname}={encoded}; Path=/; Max-Age={max_age}; SameSite=Lax')};"
        )
    if not statements:
        return
    js = "<script>try{" + "".join(statements) + "}catch(e){}</script>"
    components.html(js, height=0, width=0)


def _persist_session_cookies(
    cookie_manager: Any | None,
    known_share_ids: list[str],
    selected_share_code: str,
    member_name: str,
    auth_token: str = "",
) -> None:
    """Persist auth token, login member name, allowed share codes, and last opened trip with expires_at."""
    shares_csv = ",".join(known_share_ids)
    clean_member = member_name.strip() or "自分"
    clean_token = auth_token.strip()
    state_sig = (shares_csv, selected_share_code, clean_member, clean_token)
    if st.session_state.get("_synced_cookie_state") == state_sig:
        return
    st.session_state["_synced_cookie_state"] = state_sig

    max_age_sec = COOKIE_EXPIRE_DAYS * 86400
    if cookie_manager is None:
        _emit_fallback_cookie_js(
            {
                "tm_share_ids": (shares_csv, max_age_sec if shares_csv else 0),
                "tm_selected_share": (selected_share_code, max_age_sec if selected_share_code else 0),
                "tm_member_name": (clean_member, max_age_sec),
                "tm_auth_token": (clean_token, max_age_sec if clean_token else 0),
            }
        )
        return

    expires_at = datetime.now() + timedelta(days=COOKIE_EXPIRE_DAYS)
    cookie_pairs: list[tuple[str, str, str]] = [
        ("tm_share_ids", shares_csv, "set_tm_share_ids"),
        ("tm_selected_share", selected_share_code, "set_tm_selected_share"),
        ("tm_member_name", clean_member, "set_tm_member_name"),
    ]
    if clean_token:
        cookie_pairs.append(("tm_auth_token", clean_token, "set_tm_auth_token"))
    elif st.session_state.get("_clear_auth_cookie_pending"):
        cookie_pairs.append(("tm_auth_token", "", "set_tm_auth_token"))
        st.session_state.pop("_clear_auth_cookie_pending", None)

    for cname, cval, ckey in cookie_pairs:
        try:
            cookie_manager.set(
                cname,
                cval,
                key=ckey,
                path="/",
                expires_at=expires_at,
                same_site="lax",
            )
        except Exception:
            pass


def _apply_authenticated_session(
    client: ApiClient,
    cookie_manager: Any | None,
    auth_res: dict[str, Any],
) -> None:
    """Activate a newly registered or logged-in account session and rerun."""
    token = (auth_res.get("token") or "").strip()
    user = auth_res.get("user") or {}
    saved_codes = [
        c.strip().upper()
        for c in (auth_res.get("share_codes") or [])
        if c and str(c).strip()
    ]
    merged_codes = list(
        dict.fromkeys(saved_codes + list(st.session_state.get("known_share_ids", [])))
    )
    st.session_state["auth_token"] = token
    st.session_state["auth_user"] = user
    st.session_state["_verified_auth_token"] = token
    st.session_state.pop("_logged_out_this_session", None)
    st.session_state.pop("_cleared_active_trip", None)
    st.session_state["known_share_ids"] = merged_codes
    disp_name = (user.get("display_name") or user.get("username") or "").strip()
    if disp_name:
        st.session_state["current_member_name"] = disp_name
    client.set_auth_token(token)
    client.invalidate_all(keep_static=True)
    st.session_state.pop("_synced_cookie_state", None)
    st.toast(f"「{disp_name or 'ユーザー'}」としてログインしました。")
    st.rerun()


def _clear_local_auth_state(
    client: ApiClient,
    toast_message: str,
) -> None:
    """Clear local session auth state, query params, and trigger cookie cleanup on rerun."""
    client.set_auth_token(None)
    client.invalidate_all(keep_static=True)
    st.session_state.pop("auth_token", None)
    st.session_state.pop("auth_user", None)
    st.session_state.pop("_verified_auth_token", None)
    st.session_state["_logged_out_this_session"] = True
    st.session_state["_clear_auth_cookie_pending"] = True
    st.session_state.pop("_cleared_active_trip", None)
    st.session_state["known_share_ids"] = []
    st.session_state.pop("selected_trip_id", None)
    st.session_state.pop("summary_editing_trip_id", None)
    st.session_state["current_member_name"] = "自分"
    st.session_state["home_show_trip_edit"] = False
    for qp_key in ("trip", "share", "shares", "summary_trip"):
        st.query_params.pop(qp_key, None)

    st.session_state.pop("_synced_cookie_state", None)
    st.toast(toast_message)
    st.rerun()


def _perform_logout(client: ApiClient, cookie_manager: Any | None) -> None:
    """Log out the current account, clear local trip access state, and rerun."""
    del cookie_manager
    try:
        client.logout()
    except ApiClientError:
        pass
    _clear_local_auth_state(client, "ログアウトしました。")


def _register_known_share_id(share_id: str | None) -> None:
    if not share_id:
        return
    clean = share_id.strip().upper()
    if not clean:
        return
    known: list[str] = list(st.session_state.get("known_share_ids", []))
    if clean not in known:
        known.append(clean)
        st.session_state["known_share_ids"] = known


def _sync_query_params(
    trip_map: dict[int, dict[str, Any]] | None = None,
    is_cloud_mode: bool | None = None,
) -> None:
    if trip_map is None:
        trip_map = st.session_state.get("_active_trip_map")
    if is_cloud_mode is None:
        is_cloud_mode = bool(st.session_state.get("_is_isolated_mode") or st.session_state.get("_is_cloud_mode"))

    page = st.session_state.get("current_page", PAGE_HOME)
    st.query_params["page"] = page
    st.session_state["_last_synced_qp_page"] = page

    trip_id = st.session_state.get("selected_trip_id")
    if trip_id is not None:
        st.query_params["trip"] = str(trip_id)
        if trip_map and trip_id in trip_map:
            code = (
                trip_map[trip_id].get("share_code")
                or trip_map[trip_id].get("share_id")
                or ""
            ).strip()
            if code:
                st.query_params["share"] = code
    else:
        st.query_params.pop("trip", None)
        st.query_params.pop("share", None)

    sum_id = st.session_state.get("summary_editing_trip_id")
    if sum_id is not None:
        st.query_params["summary_trip"] = str(sum_id)
    else:
        st.query_params.pop("summary_trip", None)

    if is_cloud_mode:
        if st.session_state.get("auth_user"):
            st.query_params.pop("shares", None)
        else:
            known = st.session_state.get("known_share_ids", [])
            if known:
                st.query_params["shares"] = ",".join(known)
            else:
                st.query_params.pop("shares", None)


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
    st.rerun(scope="app")


def _render_back_home_bar(title: str | None = None, key_suffix: str = "sub") -> None:
    col_l, col_r = st.columns([4, 1.2])
    if title:
        col_l.subheader(title)
    if col_r.button("← ホームへ戻る", key=f"back_home_btn_{key_suffix}", use_container_width=True):
        _navigate_to(PAGE_HOME)


def _ensure_default_trip(client: ApiClient) -> dict[str, Any]:
    """旅行データ未作成のまま計画・Wishへ進んだ場合に、デフォルトの旅行データを自動作成する."""
    today = date.today()
    try:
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
    except ApiClientError as exc:
        st.error(f"旅行データの作成に失敗しました: {exc}")
        st.stop()
    _register_known_share_id(created.get("share_code") or created.get("share_id"))
    st.session_state.pop("_cleared_active_trip", None)
    st.session_state["selected_trip_id"] = created["id"]
    _sync_query_params({created["id"]: created})
    return created


def _render_create_trip_form(client: ApiClient, key_prefix: str) -> None:
    today = date.today()
    with st.form(f"{key_prefix}_trip_form"):
        title = st.text_input("旅行タイトル*", placeholder="例: 秋の京都ゆる旅 / 沖縄ライブ遠征")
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
        members_raw = st.text_input(
            "一緒に参加するメンバー（カンマ区切り・任意）",
            placeholder="例: たろう, はなこ",
        )

        submitted = st.form_submit_button("この条件で旅行を作成する", type="primary", use_container_width=True)
        if submitted:
            clean_title = title.strip()
            if not clean_title:
                st.error("旅行タイトルを入力してください。")
                return
            if end_w < start_w:
                st.error("終了日は開始日以降にしてください。")
                return
            if use_must and not (start_w <= must_date <= end_w):
                st.error("絶対にいたい日は出発可能期間内に設定してください。")
                return
            try:
                created = client.create_trip(
                    {
                        "title": clean_title,
                        "origin": origin.strip(),
                        "destination": destination.strip(),
                        "start_window": start_w.isoformat(),
                        "end_window": end_w.isoformat(),
                        "nights": int(nights),
                        "must_include_date": must_date.isoformat() if use_must else None,
                        "budget": int(budget),
                    }
                )
                member_names = list(
                    dict.fromkeys(
                        part.strip()
                        for part in members_raw.replace("、", ",").replace("，", ",").split(",")
                        if part.strip()
                    )
                )
                for m_name in member_names:
                    if m_name == "自分":
                        continue
                    try:
                        client.add_member(
                            created["id"],
                            m_name,
                            role="メンバー",
                        )
                    except ApiClientError:
                        pass
                _register_known_share_id(
                    created.get("share_code") or created.get("share_id")
                )
                st.session_state.setdefault("current_member_name", "自分")
                st.session_state.pop("_cleared_active_trip", None)
                st.session_state["selected_trip_id"] = created["id"]
                _sync_query_params({created["id"]: created})
                st.success("旅行を作成しました！")
                st.rerun()
            except ApiClientError as exc:
                st.error(str(exc))


def _get_trip_members_safe(client: ApiClient, trip_id: int) -> list[dict[str, Any]]:
    try:
        return client.list_members(trip_id)
    except ApiClientError:
        return []


def _render_trip_hero(
    trip: dict[str, Any],
    members: list[dict[str, Any]] | None = None,
    *,
    client: ApiClient | None = None,
    show_header_cover: bool = False,
) -> None:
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
    members_txt = ""
    if members:
        names = "・".join(m["name"] for m in members)
        members_txt = f" | メンバー: {html.escape(names)}（{len(members)}名）"
    share_code = (trip.get("share_code") or trip.get("share_id") or "").strip()
    share_txt = f" | 参加コード: {html.escape(share_code)}" if share_code else ""

    cover_html = ""
    if show_header_cover and client is not None and trip.get("header_image_url"):
        cover_uri = _photo_data_uri(
            client,
            {"image_url": trip["header_image_url"], "original_filename": "header.jpg"},
        )
        if cover_uri:
            cover_html = (
                "<div style='position:relative;margin:-16px -20px 14px -20px;overflow:hidden;"
                "border-radius:14px 14px 0 0;max-height:220px;'>"
                f"<img src='{cover_uri}' alt='まとめヘッダー画像' "
                "style='width:100%;height:220px;object-fit:cover;display:block;' />"
                "<span style='position:absolute;top:12px;left:14px;background:rgba(15,118,110,0.92);"
                "color:#FFFFFF;padding:4px 12px;border-radius:999px;font-size:12px;font-weight:700;"
                "box-shadow:0 2px 6px rgba(15,23,42,0.22);'>✓ ヘッダー画像に選択済み</span>"
                "</div>"
            )

    st.markdown(
        f"""
        <div class="trip-hero">
          {cover_html}
          <h2>{html.escape(trip['title'])}{badge_html}</h2>
          <div class="trip-meta">
            {html.escape(route_txt)} | {html.escape(date_txt)} | 総予算: ¥{trip['budget']:,}{members_txt}{share_txt}
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def main() -> None:
    client = ApiClient()
    cookie_manager = _get_cookie_manager()
    _pull_browser_history_changes()

    st.session_state.setdefault("plan_section", "bookings")
    st.session_state.setdefault("booking_category", "transport")
    cookie_member = _read_cookie("tm_member_name", cookie_manager)
    if "current_member_name" not in st.session_state:
        st.session_state["current_member_name"] = cookie_member or "自分"
    elif (
        cookie_member
        and st.session_state.get("current_member_name") == "自分"
        and not st.session_state.get("_member_name_edited")
    ):
        st.session_state["current_member_name"] = cookie_member
    if st.session_state["current_page"] not in VALID_PAGES:
        st.session_state["current_page"] = PAGE_HOME

    healthy = client.health()
    if not healthy:
        st.error("API未接続 (`./run.sh` または uvicorn を起動してください)")
        st.stop()

    info = client.storage_info()
    is_cloud_mode = info.get("storage_mode") == "supabase"
    is_isolated_mode = _is_isolated_session_mode(is_cloud_mode)
    st.session_state["_is_cloud_mode"] = is_cloud_mode
    st.session_state["_is_isolated_mode"] = is_isolated_mode
    client.set_cloud_ttl(60.0 if is_cloud_mode else None)
    client.sync_revisions()

    if "known_share_ids" not in st.session_state:
        st.session_state["known_share_ids"] = []

    # Restore authenticated account from session_state or persistent browser cookie
    active_token = (st.session_state.get("auth_token") or "").strip()
    if not active_token and not st.session_state.get("_logged_out_this_session"):
        active_token = _read_cookie("tm_auth_token", cookie_manager).strip()

    if active_token:
        client.set_auth_token(active_token)
        if (
            st.session_state.get("_verified_auth_token") != active_token
            or "auth_user" not in st.session_state
        ):
            try:
                me = client.get_me()
                st.session_state["auth_token"] = active_token
                st.session_state["auth_user"] = me["user"]
                st.session_state["_verified_auth_token"] = active_token
                for code in me.get("share_codes", []):
                    _register_known_share_id(code)
                disp = (me["user"].get("display_name") or "").strip()
                if disp and (
                    st.session_state.get("current_member_name") in (None, "", "自分")
                    and not st.session_state.get("_member_name_edited")
                ):
                    st.session_state["current_member_name"] = disp
            except ApiClientError:
                client.set_auth_token(None)
                st.session_state.pop("auth_token", None)
                st.session_state.pop("auth_user", None)
                st.session_state.pop("_verified_auth_token", None)
                active_token = ""

    auth_user: dict[str, Any] | None = st.session_state.get("auth_user")

    # Merge cookies & query params on every pass (only merge guest cookie shares when not logged out)
    if not st.session_state.get("_logged_out_this_session"):
        for raw_src in (
            "" if auth_user else _read_cookie("tm_share_ids", cookie_manager),
            st.query_params.get("shares", ""),
        ):
            for code in _parse_share_codes_csv(raw_src):
                _register_known_share_id(code)
    else:
        for code in _parse_share_codes_csv(st.query_params.get("shares", "")):
            _register_known_share_id(code)

    incoming_share = st.query_params.get("share", "").strip()
    qp_trip_raw = (st.query_params.get("trip") or "").strip()
    if not incoming_share and qp_trip_raw and not qp_trip_raw.isdigit():
        incoming_share = qp_trip_raw

    if incoming_share and st.session_state.get("_last_handled_share") != incoming_share:
        try:
            resolved = client.get_trip_by_share_id(incoming_share)
            _register_known_share_id(
                resolved.get("share_code") or resolved.get("share_id")
            )
            st.session_state.pop("_cleared_active_trip", None)
            st.session_state["selected_trip_id"] = resolved["id"]
            st.session_state["_last_handled_share"] = incoming_share
        except ApiClientError as exc:
            st.warning(f"共有コード「{incoming_share}」を開けませんでした: {exc}")
            st.session_state["_last_handled_share"] = incoming_share

    try:
        if auth_user is not None or is_isolated_mode:
            trips = client.list_trips(
                share_ids=st.session_state.get("known_share_ids", [])
            )
            client.allowed_trip_ids = [t["id"] for t in trips]
            if auth_user is not None:
                for t in trips:
                    _register_known_share_id(t.get("share_code") or t.get("share_id"))
        else:
            trips = client.list_trips()
            for t in trips:
                _register_known_share_id(t.get("share_code") or t.get("share_id"))
    except ApiClientError as exc:
        st.error(str(exc))
        st.stop()

    trip_map: dict[int, dict[str, Any]] = {t["id"]: t for t in trips}
    st.session_state["_active_trip_map"] = trip_map

    if "selected_trip_id" not in st.session_state and not st.session_state.get(
        "_cleared_active_trip"
    ):
        if qp_trip_raw and qp_trip_raw.isdigit() and int(qp_trip_raw) in trip_map:
            st.session_state["selected_trip_id"] = int(qp_trip_raw)
        else:
            cookie_selected = (
                ""
                if st.session_state.get("_logged_out_this_session")
                else _read_cookie("tm_selected_share", cookie_manager).strip().upper()
            )
            target_code = incoming_share.upper() or cookie_selected
            if target_code:
                matched_trip = next(
                    (
                        t
                        for t in trips
                        if (t.get("share_code") or t.get("share_id") or "").upper()
                        == target_code
                    ),
                    None,
                )
                if matched_trip is not None:
                    st.session_state["selected_trip_id"] = matched_trip["id"]
            if (
                "selected_trip_id" not in st.session_state
                and auth_user is not None
                and trips
            ):
                st.session_state["selected_trip_id"] = trips[0]["id"]

    qp_sum = st.query_params.get("summary_trip")
    if qp_sum and qp_sum.isdigit() and int(qp_sum) in trip_map:
        st.session_state["summary_editing_trip_id"] = int(qp_sum)

    current_id = st.session_state.get("selected_trip_id")
    selected_id: int | None = current_id if current_id in trip_map else None
    if selected_id is None and "trip" in st.query_params:
        st.query_params.pop("trip", None)

    if is_isolated_mode or auth_user is not None:
        # Keep URL query params & expires_at cookies synchronized so closing/reopening tabs restores login & trip.
        _sync_query_params(trip_map, is_cloud_mode=is_isolated_mode)
        selected_code = ""
        if selected_id is not None and selected_id in trip_map:
            selected_code = (
                trip_map[selected_id].get("share_code")
                or trip_map[selected_id].get("share_id")
                or ""
            ).strip()
        _persist_session_cookies(
            cookie_manager,
            st.session_state.get("known_share_ids", []),
            selected_code,
            st.session_state.get("current_member_name", "自分"),
            auth_token=st.session_state.get("auth_token", ""),
        )

    with st.sidebar:
        _render_sidebar_home_button()
        if auth_user is not None:
            st.caption(
                f"ログイン中: {auth_user.get('display_name') or auth_user['username']}（ID: {auth_user['username']}）"
            )
            st.caption("旅行計画はアカウントに自動保存中")
            if st.button(
                "ログアウト",
                key="sidebar_logout_btn",
                use_container_width=True,
            ):
                _perform_logout(client, cookie_manager)
        else:
            st.caption(f"ログイン中: {st.session_state.get('current_member_name', '自分')}")
            if st.button(
                "ログイン / アカウント登録",
                key="sidebar_open_auth_btn",
                use_container_width=True,
            ):
                open_auth_dialog(
                    client,
                    lambda res: _apply_authenticated_session(
                        client, cookie_manager, res
                    ),
                )
        if is_cloud_mode:
            st.caption("保存先: Supabaseクラウド同期")
            if st.button(
                "最新に更新",
                key="sidebar_force_refresh_btn",
                help="他のメンバーの最新変更をSupabaseから再読み込みします",
                use_container_width=True,
            ):
                client.invalidate_all(keep_static=True)
                st.rerun(scope="app")
            if info.get("has_local_sqlite"):
                with st.expander("ローカルSQLiteをSupabaseへ同期", expanded=False):
                    st.caption(
                        "このPCのローカルSQLiteに保存されていた旅行データをSupabaseへアップロードします。"
                    )
                    if st.button(
                        "ローカルデータをSupabaseへ同期する",
                        key="sync_sqlite_to_supabase_btn",
                        use_container_width=True,
                    ):
                        try:
                            res = client.sync_sqlite_to_supabase()
                            for sid in res.get("share_ids", []):
                                _register_known_share_id(sid)
                            _sync_query_params(trip_map, is_cloud_mode=True)
                            st.success(
                                f"同期完了: 旅行 {res['synced_trips']}件 / "
                                f"予約 {res['synced_bookings']}件 / "
                                f"Wish {res['synced_wish_items']}件 / "
                                f"写真 {res['synced_photos']}枚"
                            )
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))

        with st.expander("新しい旅行を設定", expanded=False):
            _render_create_trip_form(client, "sidebar")

        with st.expander("参加コードで参加", expanded=False):
            with st.form("sidebar_join_trip_form", clear_on_submit=True):
                j_code = st.text_input(
                    "参加コード",
                    placeholder="例: A7K9M2X4",
                    key="sidebar_join_code",
                )
                j_name = st.text_input(
                    "あなたの名前",
                    placeholder="例: はなこ",
                    key="sidebar_join_name",
                )
                if st.form_submit_button("計画に参加する", type="primary", use_container_width=True):
                    clean_code = extract_share_id_from_input(j_code)
                    if not clean_code or not j_name.strip():
                        st.error("参加コードと名前を入力してください。")
                    else:
                        try:
                            joined = client.join_trip(clean_code, j_name.strip())
                            _register_known_share_id(
                                joined["trip"].get("share_code")
                                or joined["trip"].get("share_id")
                            )
                            st.session_state["current_member_name"] = joined["member"]["name"]
                            st.session_state.pop("_cleared_active_trip", None)
                            st.session_state["selected_trip_id"] = joined["trip"]["id"]
                            st.query_params.pop("invite", None)
                            st.toast(f"「{joined['trip']['title']}」に参加しました。")
                            _navigate_to(PAGE_PLAN)
                        except ApiClientError as exc:
                            st.error(str(exc))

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
                    st.session_state.pop("_cleared_active_trip", None)
                    st.session_state["selected_trip_id"] = tid
                    _sync_query_params(trip_map, is_cloud_mode=is_cloud_mode)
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
                try:
                    t_photos = client.list_photos(tid)
                except ApiClientError:
                    t_photos = []
                if t_photos:
                    with st.expander(f"写真 ({len(t_photos)}枚)", expanded=False):
                        shown = t_photos[:3]
                        p_cols = st.columns(len(shown))
                        thumb_css_parts: list[str] = []
                        for col, ph in zip(p_cols, shown):
                            uri = _photo_data_uri(client, ph)
                            if uri:
                                pid = ph["id"]
                                thumb_css_parts.append(
                                    f"""
                                    .st-key-sidebar_zoom_photo_{pid} button {{
                                      width: 48px !important;
                                      min-width: 48px !important;
                                      height: 36px !important;
                                      min-height: 36px !important;
                                      padding: 0 !important;
                                      border-radius: 6px !important;
                                      border: 1px solid #E2E8F0 !important;
                                      background-image: url("{uri}") !important;
                                      background-size: cover !important;
                                      background-position: center !important;
                                      background-color: transparent !important;
                                    }}
                                    .st-key-sidebar_zoom_photo_{pid} button p {{
                                      display: none !important;
                                    }}
                                    """
                                )
                                if col.button(" ", key=f"sidebar_zoom_photo_{pid}"):
                                    open_photo_preview_dialog(client, ph)
                        if thumb_css_parts:
                            st.markdown(
                                f"<style>{''.join(thumb_css_parts)}</style>",
                                unsafe_allow_html=True,
                            )
                        if len(t_photos) > 3:
                            st.caption(f"ほか {len(t_photos) - 3} 枚")

        if auth_user is not None:
            st.markdown(
                """
                <style>
                  .st-key-sidebar_delete_account_btn {
                    display: flex;
                    justify-content: flex-end;
                    margin-top: 28px;
                  }
                  .st-key-sidebar_delete_account_btn button {
                    background: transparent !important;
                    border: none !important;
                    box-shadow: none !important;
                    color: #94A3B8 !important;
                    padding: 2px 4px !important;
                    min-height: 22px !important;
                    height: auto !important;
                  }
                  .st-key-sidebar_delete_account_btn button p {
                    font-size: 0.72rem !important;
                    font-weight: 400 !important;
                    text-decoration: underline;
                  }
                  .st-key-sidebar_delete_account_btn button:hover {
                    color: #64748B !important;
                    background: transparent !important;
                  }
                </style>
                """,
                unsafe_allow_html=True,
            )
            if st.button(
                "アカウントを消去",
                key="sidebar_delete_account_btn",
            ):
                open_delete_account_dialog(
                    client,
                    auth_user,
                    on_deleted=lambda: _clear_local_auth_state(
                        client, "アカウントを消去しました。"
                    ),
                )

    invite_code = (st.query_params.get("invite") or "").strip()
    if invite_code:
        with st.container(border=True):
            st.markdown(f"**招待コード `{invite_code}` の旅行に参加しますか？**")
            with st.form("url_invite_join_form"):
                ic1, ic2, ic3 = st.columns([2.2, 1.2, 0.8])
                inv_name = ic1.text_input(
                    "あなたの名前",
                    value=st.session_state.get("current_member_name", ""),
                    placeholder="例: はなこ",
                    key="url_invite_name",
                )
                join_clicked = ic2.form_submit_button(
                    "この旅行に参加する", type="primary", use_container_width=True
                )
                dismiss_clicked = ic3.form_submit_button("閉じる", use_container_width=True)
                if dismiss_clicked:
                    st.query_params.pop("invite", None)
                    st.rerun()
                if join_clicked:
                    if not inv_name.strip():
                        st.error("名前を入力してください。")
                    else:
                        try:
                            joined = client.join_trip(invite_code, inv_name.strip())
                            _register_known_share_id(
                                joined["trip"].get("share_code")
                                or joined["trip"].get("share_id")
                            )
                            st.session_state["current_member_name"] = joined["member"]["name"]
                            st.session_state.pop("_cleared_active_trip", None)
                            st.session_state["selected_trip_id"] = joined["trip"]["id"]
                            st.query_params.pop("invite", None)
                            st.toast(f"「{joined['trip']['title']}」に参加しました。")
                            _navigate_to(PAGE_PLAN)
                        except ApiClientError as exc:
                            st.error(str(exc))

    trip = trip_map[selected_id] if selected_id is not None else None
    current_page = st.session_state["current_page"]

    if current_page == PAGE_SUMMARY:
        editing_id = st.session_state.get("summary_editing_trip_id")
        editing_trip = trip_map.get(editing_id) if editing_id is not None else None
        if editing_trip is not None:
            _render_trip_hero(
                editing_trip,
                _get_trip_members_safe(client, editing_trip["id"]),
                client=client,
                show_header_cover=True,
            )
        render_summary_page(client, trips, on_navigate=_navigate_to)
    elif current_page == PAGE_HOME:
        try:
            all_visited = client.list_visited_regions()
        except ApiClientError:
            all_visited = []
        render_home_header(trips, all_visited, auth_user=auth_user)
        if auth_user is None:
            auth_bar_l, auth_bar_r = st.columns([3.8, 1.3])
            auth_bar_l.caption(
                "アカウント登録・ログインをすると旅行計画が自動保存され、URLを控えなくても別の端末やブラウザから開けます。"
            )
            if auth_bar_r.button(
                "ログイン / アカウント登録",
                key="home_open_auth_btn",
                use_container_width=True,
            ):
                open_auth_dialog(
                    client,
                    lambda res: _apply_authenticated_session(
                        client, cookie_manager, res
                    ),
                )
        if trip is not None:
            _render_trip_hero(trip, _get_trip_members_safe(client, trip["id"]))
        else:
            st.markdown(
                """
                <style>
                  .st-key-home_new_trip_box [data-testid="stExpander"] {
                    border-radius: 10px;
                    border: 1px solid #E2E8F0;
                    background-color: #F8FAFC;
                  }
                  .st-key-home_new_trip_box [data-testid="stExpander"] summary p {
                    font-size: 1.02rem !important;
                    font-weight: 600 !important;
                    color: #0F172A !important;
                  }
                </style>
                """,
                unsafe_allow_html=True,
            )
            with st.container(key="home_new_trip_box"):
                with st.expander("新しい旅行を作る", expanded=False):
                    _render_create_trip_form(client, "home_new_trip")
        render_home_page(
            client,
            trip,
            trips,
            on_navigate=_navigate_to,
            all_visited=all_visited,
        )
    elif current_page == PAGE_PLAN:
        if trip is None:
            if trips:
                trip = trips[0]
                st.session_state["selected_trip_id"] = trip["id"]
                _sync_query_params(trip_map, is_cloud_mode=is_isolated_mode)
            else:
                _render_back_home_bar("計画", key_suffix="plan_empty")
                st.info("まだ旅行計画がありません。ホーム画面の「新しい旅行を作る」または左サイドバーの「新しい旅行を設定」から作成してください。")
                _render_create_trip_form(client, "plan_empty")
                return
        _render_trip_hero(trip, _get_trip_members_safe(client, trip["id"]))
        render_plan_page(client, trip, on_navigate=_navigate_to)
        _render_plan_route_map(trip)
        _render_day_spots_map(client, trip)
    elif current_page == PAGE_WISHLIST:
        if trip is None:
            if trips:
                trip = trips[0]
                st.session_state["selected_trip_id"] = trip["id"]
                _sync_query_params(trip_map, is_cloud_mode=is_isolated_mode)
            else:
                _render_back_home_bar("Wish", key_suffix="wishlist")
                st.info("まだ旅行計画がありません。ホーム画面の「新しい旅行を作る」または左サイドバーの「新しい旅行を設定」から作成してください。")
                _render_create_trip_form(client, "wish_empty")
                return
        _render_trip_hero(trip, _get_trip_members_safe(client, trip["id"]))
        _render_back_home_bar("Wish", key_suffix="wishlist")
        render_wishlist_tab(client, trip, on_navigate=_navigate_to)


if __name__ == "__main__":
    main()