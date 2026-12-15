"""Deterministic cheapest transport and lodging recommendation engine."""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any
from urllib.parse import quote_plus

from backend.services.date_search import generate_date_patterns
from backend.services.exif_geo import JAPAN_PREFECTURES, PREFECTURE_BY_CODE

CITY_TO_PREF_CODE: dict[str, str] = {
    "札幌": "JP-01",
    "新千歳": "JP-01",
    "函館": "JP-01",
    "旭川": "JP-01",
    "小樽": "JP-01",
    "富良野": "JP-01",
    "仙台": "JP-04",
    "盛岡": "JP-03",
    "青森": "JP-02",
    "秋田": "JP-05",
    "山形": "JP-06",
    "郡山": "JP-07",
    "水戸": "JP-08",
    "宇都宮": "JP-09",
    "日光": "JP-09",
    "高崎": "JP-10",
    "草津": "JP-10",
    "大宮": "JP-11",
    "川越": "JP-11",
    "成田": "JP-12",
    "舞浜": "JP-12",
    "新宿": "JP-13",
    "渋谷": "JP-13",
    "品川": "JP-13",
    "上野": "JP-13",
    "池袋": "JP-13",
    "羽田": "JP-13",
    "東京駅": "JP-13",
    "横浜": "JP-14",
    "鎌倉": "JP-14",
    "箱根": "JP-14",
    "金沢": "JP-17",
    "軽井沢": "JP-20",
    "松本": "JP-20",
    "高山": "JP-21",
    "熱海": "JP-22",
    "浜松": "JP-22",
    "名古屋": "JP-23",
    "中部": "JP-23",
    "セントレア": "JP-23",
    "伊勢": "JP-24",
    "大津": "JP-25",
    "祇園": "JP-26",
    "嵐山": "JP-26",
    "梅田": "JP-27",
    "難波": "JP-27",
    "新大阪": "JP-27",
    "関空": "JP-27",
    "伊丹": "JP-27",
    "関西": "JP-27",
    "神戸": "JP-28",
    "姫路": "JP-28",
    "白浜": "JP-30",
    "出雲": "JP-32",
    "松江": "JP-32",
    "倉敷": "JP-33",
    "宮島": "JP-34",
    "尾道": "JP-34",
    "下関": "JP-35",
    "萩": "JP-35",
    "高松": "JP-37",
    "松山": "JP-38",
    "道後": "JP-38",
    "博多": "JP-40",
    "天神": "JP-40",
    "小倉": "JP-40",
    "長崎": "JP-42",
    "佐世保": "JP-42",
    "別府": "JP-44",
    "由布院": "JP-44",
    "湯布院": "JP-44",
    "那覇": "JP-47",
    "石垣": "JP-47",
    "宮古": "JP-47",
}

HIGH_COST_PREFS = {"JP-13", "JP-26", "JP-27", "JP-47", "JP-01"}
MID_COST_PREFS = {"JP-14", "JP-12", "JP-23", "JP-28", "JP-40", "JP-17", "JP-34"}


def resolve_prefecture(place_text: str) -> dict[str, Any] | None:
    """Resolve a free-text origin/destination into a Japanese prefecture dict."""
    cleaned = place_text.strip()
    if not cleaned:
        return None

    for pref in JAPAN_PREFECTURES:
        short = pref["name"].rstrip("都府県")
        if pref["name"] in cleaned or (len(short) >= 2 and short in cleaned):
            return pref

    for alias, code in CITY_TO_PREF_CODE.items():
        if alias in cleaned:
            return PREFECTURE_BY_CODE.get(code)

    return None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate great-circle distance in kilometers between two coordinates."""
    r = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return round(2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 1)


def _count_weekend_nights(start_d: date, nights: int) -> int:
    """Count Friday (4) and Saturday (5) nights in the stay."""
    count = 0
    for i in range(nights):
        if (start_d + timedelta(days=i)).weekday() in (4, 5):
            count += 1
    return count


def _pick_recommended_dates(
    trip: dict[str, Any],
    date_candidates: list[dict[str, Any]],
) -> tuple[date, date, str]:
    """Pick the best start/end date pair (confirmed -> cheapest candidate -> weekday-heavy)."""
    nights = int(trip["nights"])
    if trip.get("confirmed_start_date"):
        s_d = date.fromisoformat(trip["confirmed_start_date"])
        return s_d, s_d + timedelta(days=nights), "確定済みの日程"

    priced = [
        c
        for c in date_candidates
        if c.get("transport_cost") is not None or c.get("lodging_cost") is not None
    ]
    if priced:
        cheapest = min(
            priced,
            key=lambda c: (
                (c.get("transport_cost") or 0) + (c.get("lodging_cost") or 0),
                c["start_date"],
            ),
        )
        return (
            date.fromisoformat(cheapest["start_date"]),
            date.fromisoformat(cheapest["end_date"]),
            "登録済みの実価格の中で最安の日程",
        )

    start_w = date.fromisoformat(trip["start_window"])
    end_w = date.fromisoformat(trip["end_window"])
    must_d = (
        date.fromisoformat(trip["must_include_date"])
        if trip.get("must_include_date")
        else None
    )
    patterns = generate_date_patterns(start_w, end_w, nights, must_d)
    if patterns:
        best_s, best_e = min(
            patterns,
            key=lambda pair: (_count_weekend_nights(pair[0], nights), pair[0]),
        )
        return best_s, best_e, "金曜・土曜泊を避けた平日中心の最安傾向日程"

    return start_w, start_w + timedelta(days=nights), "探索期間開始日ベースの目安日程"


def _round_100(val: float) -> int:
    return max(500, int(round(val / 100.0) * 100))


def _build_search_url_for_mode(
    mode: str,
    origin: str,
    destination: str,
    start_d: date,
    end_d: date,
) -> tuple[str, str]:
    orig_q = origin.strip() or "東京"
    dest_q = destination.strip() or "大阪"

    if "LCC" in mode or "航空" in mode:
        # Skyscannerの日付・区間指定済み検索（そのまま航空会社・代理店の予約画面へ進める）
        q = f"{orig_q} {dest_q}"
        url = (
            f"https://www.skyscanner.jp/transport/flights/"
            f"?oym={start_d.strftime('%y%m')}&iym={end_d.strftime('%y%m')}"
            f"&selectedoday={start_d.strftime('%d')}&selectediday={end_d.strftime('%d')}"
            f"&q={quote_plus(q)}"
        )
        return (url, "Skyscannerで最安便を予約")

    if "バス" in mode:
        # バス比較なび（発着地・乗車日を指定した最安一覧・予約ページへ直行）
        ymd = start_d.strftime("%Y-%m-%d")
        url = (
            f"https://www.bushikaku.net/search/"
            f"?from={quote_plus(orig_q)}&to={quote_plus(dest_q)}&date={ymd}"
        )
        return (url, "バス比較なびで最安便を予約")

    if "フェリー" in mode:
        # 楽天トラベル・フェリー予約検索または運航会社一覧へ
        url = f"https://www.jalan.net/kankou/spt_guide000000180541/"
        return (
            f"https://travel.rakuten.co.jp/ferry/?f_keyword={quote_plus(orig_q + ' ' + dest_q)}",
            "フェリー予約サイトで探す",
        )

    if "新幹線" in mode:
        return (
            "https://www.eki-net.com/Personal/Top/Index",
            "えきねっとで空席検索・予約",
        )

    return (
        f"https://transit.yahoo.co.jp/search/result?from={quote_plus(orig_q)}&to={quote_plus(dest_q)}"
        f"&y={start_d.year}&m={start_d.month:02d}&d={start_d.day:02d}",
        "Yahoo!乗換案内で最安ルートを見る",
    )


def _make_transport_option(
    *,
    mode: str,
    booking_type: str,
    origin: str,
    destination: str,
    min_cost: int,
    max_cost: int,
    duration_hint: str,
    reason: str,
    start_d: date,
    end_d: date,
) -> dict[str, Any]:
    est = _round_100((min_cost + max_cost) / 2)
    route_lbl = f"{origin.strip() or '出発地'}→{destination.strip() or '目的地'}"
    search_url, search_label = _build_search_url_for_mode(
        mode, origin, destination, start_d, end_d
    )
    return {
        "mode": mode,
        "booking_type": booking_type,
        "suggested_title": f"【{mode.split('（')[0]}】{route_lbl}（往復目安）",
        "estimated_cost": est,
        "min_cost": _round_100(min_cost),
        "max_cost": _round_100(max_cost),
        "duration_hint": duration_hint,
        "reason": reason,
        "search_url": search_url,
        "search_label": search_label,
        "is_cheapest": False,
    }


def _build_transport_recommendations(
    origin: str,
    destination: str,
    orig_pref: dict[str, Any] | None,
    dest_pref: dict[str, Any] | None,
    distance_km: float | None,
    start_d: date,
    end_d: date,
    weekend_nights: int,
) -> list[dict[str, Any]]:
    wk_mult = 1.12 if weekend_nights > 0 else 1.0
    orig_code = orig_pref["code"] if orig_pref else None
    dest_code = dest_pref["code"] if dest_pref else None
    options: list[dict[str, Any]] = []

    involves_okinawa = ("JP-47" in (orig_code, dest_code)) and (orig_code != dest_code)
    involves_hokkaido = ("JP-01" in (orig_code, dest_code)) and (orig_code != dest_code)

    if involves_okinawa:
        dist = distance_km or 1500.0
        lcc_base = 11000 + dist * 6.5
        fsc_base = 24000 + dist * 10.0
        options.append(
            _make_transport_option(
                mode="LCC（格安航空券）",
                booking_type="飛行機",
                origin=origin,
                destination=destination,
                min_cost=int(lcc_base * 0.85 * wk_mult),
                max_cost=int(lcc_base * 1.35 * wk_mult),
                duration_hint="片道 約2〜3時間",
                reason="沖縄路線はPeach・Jetstar等のLCC早割が圧倒的に最安です。",
                start_d=start_d,
                end_d=end_d,
            )
        )
        options.append(
            _make_transport_option(
                mode="大手航空（早割・タイムセール）",
                booking_type="飛行機",
                origin=origin,
                destination=destination,
                min_cost=int(fsc_base * 0.8 * wk_mult),
                max_cost=int(fsc_base * 1.25 * wk_mult),
                duration_hint="片道 約2〜3時間",
                reason="受託手荷物込みならJAL/ANAのセール運賃が逆転する場合があります。",
                start_d=start_d,
                end_d=end_d,
            )
        )
        options.append(
            _make_transport_option(
                mode="フェリー",
                booking_type="その他",
                origin=origin,
                destination=destination,
                min_cost=26000,
                max_cost=38000,
                duration_hint="片道 25時間以上",
                reason="鹿児島等からの長距離フェリー。時間はかかりますが宿泊費を兼ねられます。",
                start_d=start_d,
                end_d=end_d,
            )
        )
    elif involves_hokkaido:
        dist = distance_km or 830.0
        lcc_base = 9500 + dist * 6.0
        options.append(
            _make_transport_option(
                mode="LCC（格安航空券）",
                booking_type="飛行機",
                origin=origin,
                destination=destination,
                min_cost=int(lcc_base * 0.85 * wk_mult),
                max_cost=int(lcc_base * 1.35 * wk_mult),
                duration_hint="片道 約1時間30分〜2時間",
                reason="北海道方面はLCC（新千歳便など）が時間・料金ともに最安になりやすいです。",
                start_d=start_d,
                end_d=end_d,
            )
        )
        options.append(
            _make_transport_option(
                mode="フェリー（大洗・仙台・舞鶴等）",
                booking_type="その他",
                origin=origin,
                destination=destination,
                min_cost=16000,
                max_cost=26000,
                duration_hint="片道 18〜21時間",
                reason="2等船室なら夜間の移動と宿代を兼ねて安く抑えられます。",
                start_d=start_d,
                end_d=end_d,
            )
        )
        if dist <= 1000:
            shink_base = 24000 + dist * 22.0
            options.append(
                _make_transport_option(
                    mode="新幹線（早割・トクだ値）",
                    booking_type="新幹線",
                    origin=origin,
                    destination=destination,
                    min_cost=int(shink_base * 0.75),
                    max_cost=int(shink_base * 1.05),
                    duration_hint="片道 約4時間〜",
                    reason="えきねっとトクだ値等の早割が取れれば乗換なしで快適に移動できます。",
                    start_d=start_d,
                    end_d=end_d,
                )
            )
    elif distance_km is not None and (orig_code == dest_code or distance_km < 60.0):
        dist = max(15.0, distance_km)
        rail_cost = int(max(1200, dist * 34))
        options.append(
            _make_transport_option(
                mode="在来線・私鉄",
                booking_type="その他",
                origin=origin,
                destination=destination,
                min_cost=int(rail_cost * 0.8),
                max_cost=int(rail_cost * 1.3),
                duration_hint="片道 約30〜90分",
                reason="近距離のため在来線・私鉄の普通運賃や1日乗車券が最安です。",
                start_d=start_d,
                end_d=end_d,
            )
        )
        options.append(
            _make_transport_option(
                mode="高速バス・路線バス",
                booking_type="その他",
                origin=origin,
                destination=destination,
                min_cost=int(max(1600, dist * 40)),
                max_cost=int(max(2600, dist * 55)),
                duration_hint="片道 約1〜2時間",
                reason="直通バスがあれば乗り換えなしで移動できます。",
                start_d=start_d,
                end_d=end_d,
            )
        )
    elif distance_km is not None:
        if distance_km <= 320:
            rail_est = max(3000, distance_km * 34)
            options.append(
                _make_transport_option(
                    mode="在来線・普通列車（青春18等含む）",
                    booking_type="その他",
                    origin=origin,
                    destination=destination,
                    min_cost=int(rail_est * 0.75),
                    max_cost=int(rail_est * 1.15),
                    duration_hint="片道 約2〜5時間",
                    reason="中距離までは普通列車やお得きっぷを使うと交通費を最小限に抑えられます。",
                    start_d=start_d,
                    end_d=end_d,
                )
            )
        if 60 <= distance_km <= 950:
            bus_est = (3200 + distance_km * 14.5) * wk_mult
            dur_h = max(2, round(distance_km / 60))
            options.append(
                _make_transport_option(
                    mode="高速バス・夜行バス",
                    booking_type="その他",
                    origin=origin,
                    destination=destination,
                    min_cost=int(bus_est * 0.78),
                    max_cost=int(bus_est * 1.25),
                    duration_hint=f"片道 約{dur_h}〜{dur_h + 2}時間",
                    reason="4列シートの高速・夜行バスは最も安く、夜行なら宿1泊分も浮かせられます。",
                    start_d=start_d,
                    end_d=end_d,
                )
            )
        if distance_km >= 420:
            lcc_est = (8500 + distance_km * 8.5) * wk_mult
            options.append(
                _make_transport_option(
                    mode="LCC（格安航空券）",
                    booking_type="飛行機",
                    origin=origin,
                    destination=destination,
                    min_cost=int(lcc_est * 0.8),
                    max_cost=int(lcc_est * 1.3),
                    duration_hint="片道 約1時間15分〜2時間",
                    reason="長距離ではLCCの早割が新幹線より安く、移動時間も大幅に短縮できます。",
                    start_d=start_d,
                    end_d=end_d,
                )
            )
        if distance_km >= 100:
            shink_est = 4000 + distance_km * 48.0
            options.append(
                _make_transport_option(
                    mode="新幹線（早割・EX）",
                    booking_type="新幹線",
                    origin=origin,
                    destination=destination,
                    min_cost=int(shink_est * 0.82),
                    max_cost=int(shink_est * 1.05),
                    duration_hint="片道 約1〜4時間",
                    reason="スマートEX早特やえきねっと早割を使えば定時性を保ちつつ割引価格で乗れます。",
                    start_d=start_d,
                    end_d=end_d,
                )
            )
    else:
        # Unknown origin or destination: provide general domestic options
        options = [
            _make_transport_option(
                mode="高速バス・夜行バス",
                booking_type="その他",
                origin=origin,
                destination=destination,
                min_cost=int(6000 * wk_mult),
                max_cost=int(14000 * wk_mult),
                duration_hint="片道 約4〜9時間",
                reason="出発地・目的地が未定でも国内移動の最安候補になりやすい手段です。",
                start_d=start_d,
                end_d=end_d,
            ),
            _make_transport_option(
                mode="LCC（格安航空券）",
                booking_type="飛行機",
                origin=origin,
                destination=destination,
                min_cost=int(11000 * wk_mult),
                max_cost=int(22000 * wk_mult),
                duration_hint="片道 約1.5〜2.5時間",
                reason="遠距離の場合はLCCのセール・早割が最安候補になります。",
                start_d=start_d,
                end_d=end_d,
            ),
            _make_transport_option(
                mode="新幹線（早割・EX）",
                booking_type="新幹線",
                origin=origin,
                destination=destination,
                min_cost=14000,
                max_cost=28000,
                duration_hint="片道 約1.5〜4時間",
                reason="早割商品やぷらっとこだま等で通常より安く移動できます。",
                start_d=start_d,
                end_d=end_d,
            ),
        ]

    options.sort(key=lambda o: o["estimated_cost"])
    if options:
        options[0]["is_cheapest"] = True
    return options


def _build_lodging_search_urls(
    destination: str, start_d: date, end_d: date
) -> dict[str, str]:
    dest_clean = destination.strip() or "東京"
    nights = max(1, (end_d - start_d).days)
    rakuten_travel = (
        "https://search.travel.rakuten.co.jp/ds/undated/search"
        f"?f_keyword={quote_plus(dest_clean)}"
        f"&f_nen1={start_d.year}&f_tuki1={start_d.month}&f_hi1={start_d.day}"
        f"&f_nen2={end_d.year}&f_tuki2={end_d.month}&f_hi2={end_d.day}"
        "&f_sort=charge"
    )
    jalan = (
        "https://www.jalan.net/uw/uwp2011/uww2011init.do"
        f"?keyword={quote_plus(dest_clean)}"
        f"&stayYear={start_d.year}&stayMonth={start_d.month}&stayDay={start_d.day}"
        f"&stayCount={nights}"
    )
    google_hotels = (
        "https://www.google.com/travel/hotels"
        f"?q={quote_plus(dest_clean + ' 安い ホテル')}"
        f"&checkin={start_d.isoformat()}&checkout={end_d.isoformat()}&hl=ja"
    )
    return {
        "rakuten_travel": rakuten_travel,
        "jalan": jalan,
        "google_hotels": google_hotels,
    }


def _build_lodging_recommendations(
    destination: str,
    dest_pref: dict[str, Any] | None,
    nights: int,
    start_d: date,
    end_d: date,
    weekend_nights: int,
    wish_items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    dest_code = dest_pref["code"] if dest_pref else None
    if dest_code in HIGH_COST_PREFS:
        area_mult = 1.25
    elif dest_code in MID_COST_PREFS:
        area_mult = 1.08
    else:
        area_mult = 0.95

    wk_ratio = (weekend_nights / max(1, nights)) * 0.25
    total_mult = area_mult * (1.0 + wk_ratio)
    dest_label = destination.strip() or "目的地"
    search_urls = _build_lodging_search_urls(destination, start_d, end_d)

    tiers = [
        (
            "ゲストハウス・ホステル（ドミトリー）",
            2800,
            4000,
            "宿泊費を最優先で下げる定番。共用スペースで旅の情報交換もできます。",
        ),
        (
            "カプセルホテル・キャビン型",
            3600,
            5200,
            "駅近が多く、最低限のプライベート空間と大浴場付きでコスパが高いです。",
        ),
        (
            "格安ビジネスホテル（素泊まり・早割）",
            5200,
            7800,
            "完全個室で最安を狙うなら素泊まり＋早期予約プランが安定です。",
        ),
    ]

    options: list[dict[str, Any]] = []
    for style, base_min, base_max, reason in tiers:
        per_min = _round_100(base_min * total_mult)
        per_max = _round_100(base_max * total_mult)
        per_est = _round_100((per_min + per_max) / 2)
        options.append(
            {
                "style": style,
                "source": "estimate",
                "suggested_title": f"【{style.split('（')[0]}】{dest_label}（{nights}泊）",
                "per_night_cost": per_est,
                "total_cost": per_est * nights,
                "min_total_cost": per_min * nights,
                "max_total_cost": per_max * nights,
                "reason": reason,
                "search_urls": search_urls,
                "is_cheapest": False,
            }
        )

    wish_lodgings = [
        w
        for w in wish_items
        if w.get("category") == "宿" and int(w.get("estimated_cost") or 0) > 0
    ]
    if wish_lodgings:
        best_wish = min(wish_lodgings, key=lambda w: int(w["estimated_cost"]))
        w_total = int(best_wish["estimated_cost"])
        options.append(
            {
                "style": f"Wish登録済み: {best_wish['name']}",
                "source": "wishlist",
                "suggested_title": best_wish["name"],
                "per_night_cost": _round_100(w_total / max(1, nights)),
                "total_cost": w_total,
                "min_total_cost": w_total,
                "max_total_cost": w_total,
                "reason": "あなたがWishリストに登録した宿候補の中で最安の金額です。",
                "search_urls": search_urls,
                "is_cheapest": False,
            }
        )

    options.sort(key=lambda o: o["total_cost"])
    if options:
        options[0]["is_cheapest"] = True
    return options


def build_trip_recommendations(
    trip: dict[str, Any],
    date_candidates: list[dict[str, Any]],
    wish_items: list[dict[str, Any]],
    bookings: list[dict[str, Any]],
) -> dict[str, Any]:
    """Assemble full transport + lodging recommendations for a trip."""
    origin = trip.get("origin") or ""
    destination = trip.get("destination") or ""
    nights = int(trip["nights"])
    budget = int(trip.get("budget") or 0)

    orig_pref = resolve_prefecture(origin)
    dest_pref = resolve_prefecture(destination)
    distance_km = (
        haversine_km(orig_pref["lat"], orig_pref["lon"], dest_pref["lat"], dest_pref["lon"])
        if orig_pref and dest_pref
        else None
    )

    start_d, end_d, date_reason = _pick_recommended_dates(trip, date_candidates)
    weekend_nights = _count_weekend_nights(start_d, nights)

    transport_options = _build_transport_recommendations(
        origin=origin,
        destination=destination,
        orig_pref=orig_pref,
        dest_pref=dest_pref,
        distance_km=distance_km,
        start_d=start_d,
        end_d=end_d,
        weekend_nights=weekend_nights,
    )
    lodging_options = _build_lodging_recommendations(
        destination=destination,
        dest_pref=dest_pref,
        nights=nights,
        start_d=start_d,
        end_d=end_d,
        weekend_nights=weekend_nights,
        wish_items=wish_items,
    )

    cheapest_tr = transport_options[0]["estimated_cost"] if transport_options else 0
    cheapest_lo = lodging_options[0]["total_cost"] if lodging_options else 0
    combo_total = cheapest_tr + cheapest_lo
    remaining_after = budget - combo_total

    return {
        "trip_id": trip["id"],
        "origin_prefecture": orig_pref["name"] if orig_pref else None,
        "destination_prefecture": dest_pref["name"] if dest_pref else None,
        "distance_km": distance_km,
        "recommended_start_date": start_d.isoformat(),
        "recommended_end_date": end_d.isoformat(),
        "date_reason": date_reason,
        "cheapest_combo_total": combo_total,
        "budget": budget,
        "remaining_after_combo": remaining_after,
        "within_budget": budget == 0 or remaining_after >= 0,
        "transport_options": transport_options,
        "lodging_options": lodging_options,
        "disclaimer": "金額は距離・平日/週末傾向からの概算目安です。リンク先の最安順検索で実際の空席・空室価格を確認してください。",
    }
