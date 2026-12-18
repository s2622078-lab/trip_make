"""SNS post content fetcher (X / Instagram) and Japanese NER for shop name & address."""

from __future__ import annotations

import html
import os
import re
from typing import Any
from urllib.parse import quote_plus, urlparse

import httpx

from backend.services.exif_geo import JAPAN_PREFECTURES

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
}

_LABEL_SHOP_RE = re.compile(
    r"(?:店名|店舗名|店舗|お店|場所|スポット|施設名|名称|Store|Shop|Place)\s*[:：]\s*([^\n\r#＃]+)",
    re.IGNORECASE,
)
_LABEL_ADDR_RE = re.compile(
    r"(?:住所|所在地|アクセス|Address)\s*[:：]\s*([^\n\r#＃]+)",
    re.IGNORECASE,
)
_PIN_LINE_RE = re.compile(
    r"(?:📍|🏠|🏨|🍽️?|☕|🍜|🍺|🚩)\s*([^\n\r#＃]{2,60})"
)
_FULL_ADDR_RE = re.compile(
    r"(?:〒\s*\d{3}-\d{4}\s*)?"
    r"(?:東京都|北海道|(?:大阪|京都)府|[^\s、。・「」『』【】()（）#＃@＠]{2,3}県)"
    r"[^\n\r#＃@＠「」『』()（）]{2,45}?"
    r"(?:[0-9０-９]+[-ー−丁目番地号]+[0-9０-９\-ー−号]*)"
)
_WARD_ADDR_RE = re.compile(
    r"(?:渋谷区|新宿区|港区|中央区|千代田区|台東区|墨田区|世田谷区|目黒区|品川区|"
    r"豊島区|中野区|杉並区|中京区|東山区|下京区|左京区|右京区|浪速区|天王寺区|博多区|"
    r"表参道|原宿|代官山|中目黒|下北沢|吉祥寺|浅草|銀座|日本橋|梅田|難波|心斎橋|天神|大名)"
    r"[^\n\r#＃@＠「」『』()（）]{1,35}?"
    r"[0-9０-９]+[-ー−丁目番地号]+[0-9０-９\-ー−号]*"
)
_BRACKET_ENTITY_RE = re.compile(r"[「『【]([^「」『』【】\n\r]{2,40})[」』】]")
_SHOP_SUFFIX_RE = re.compile(
    r"([^\s、。・「」『』【】()（）#＃@＠!！?？]{2,22}"
    r"(?:カフェ|珈琲|コーヒー|ベーカリー|食堂|ラーメン|居酒屋|レストラン|ビストロ|バル|"
    r"スイーツ|神社|大社|寺|美術館|博物館|公園|展望台|温泉|旅館|ホテル|ホステル|市場|商店街))"
)
_NOISE_BRACKETS = (
    "保存版",
    "保存",
    "まとめ",
    "おすすめ",
    "拡散希望",
    "pr",
    "ad",
    "東京グルメ",
    "大阪グルメ",
    "京都グルメ",
    "東京カフェ",
    "大阪カフェ",
    "京都カフェ",
)

AREA_ALIAS_MAP: dict[str, str] = {
    "渋谷": "東京都",
    "新宿": "東京都",
    "原宿": "東京都",
    "表参道": "東京都",
    "銀座": "東京都",
    "浅草": "東京都",
    "池袋": "東京都",
    "品川": "東京都",
    "六本木": "東京都",
    "中目黒": "東京都",
    "代官山": "東京都",
    "吉祥寺": "東京都",
    "下北沢": "東京都",
    "祇園": "京都府",
    "嵐山": "京都府",
    "河原町": "京都府",
    "梅田": "大阪府",
    "難波": "大阪府",
    "なんば": "大阪府",
    "心斎橋": "大阪府",
    "道頓堀": "大阪府",
    "博多": "福岡県",
    "天神": "福岡県",
    "すすきの": "北海道",
    "小樽": "北海道",
    "函館": "北海道",
    "那覇": "沖縄県",
    "国際通り": "沖縄県",
    "栄": "愛知県",
    "みなとみらい": "神奈川県",
    "鎌倉": "神奈川県",
    "箱根": "神奈川県",
}


def _strip_html(raw: str) -> str:
    txt = re.sub(r"<br\s*/?>", "\n", raw, flags=re.IGNORECASE)
    txt = re.sub(r"</p\s*>", "\n", txt, flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html.unescape(txt)
    txt = re.sub(r"[ \t]+", " ", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt.strip()


def detect_sns_platform(url: str) -> str:
    u = (url or "").lower()
    if "x.com" in u or "twitter.com" in u:
        return "X"
    if "instagram.com" in u:
        return "Instagram"
    if "tiktok.com" in u:
        return "TikTok"
    if "youtube.com" in u or "youtu.be" in u:
        return "YouTube"
    if "maps.app.goo.gl" in u or "google.com/maps" in u:
        return "Googleマップ"
    return "Web" if u else ""


def fetch_sns_post_text(
    url: str,
    *,
    transport: httpx.BaseTransport | None = None,
) -> str:
    """Fetch public post/caption text from X or Instagram (best-effort, never raises)."""
    if not url:
        return ""
    if transport is None and "PYTEST_CURRENT_TEST" in os.environ:
        return ""

    platform = detect_sns_platform(url)
    try:
        with httpx.Client(
            timeout=5.0, headers=_HEADERS, follow_redirects=True, transport=transport
        ) as client:
            if platform == "X":
                oembed_url = f"https://publish.twitter.com/oembed?url={quote_plus(url)}"
                resp = client.get(oembed_url)
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, dict) and data.get("html"):
                        text = _strip_html(str(data["html"]))
                        if text:
                            return text
                m_tw = re.search(
                    r"(?:twitter\.com|x\.com)/([^/]+)/status/(\d+)", url, re.IGNORECASE
                )
                if m_tw:
                    fx_url = f"https://api.fxtwitter.com/{m_tw.group(1)}/status/{m_tw.group(2)}"
                    fx_resp = client.get(fx_url)
                    if fx_resp.status_code == 200:
                        fx_data = fx_resp.json()
                        tw_text = ((fx_data.get("tweet") or {}).get("text") or "").strip()
                        if tw_text:
                            return tw_text

            if platform == "Instagram":
                m_ig = re.search(
                    r"instagram\.com/(reel|p|tv)/([A-Za-z0-9_-]+)", url, re.IGNORECASE
                )
                if m_ig:
                    embed_url = (
                        f"https://www.instagram.com/{m_ig.group(1)}/{m_ig.group(2)}/embed/captioned/"
                    )
                    resp = client.get(embed_url)
                    if resp.status_code == 200:
                        m_cap = re.search(
                            r'<div[^>]*class="[^"]*Caption[^"]*"[^>]*>(.*?)</div>',
                            resp.text,
                            re.DOTALL | re.IGNORECASE,
                        )
                        if m_cap:
                            cap_txt = _strip_html(m_cap.group(1))
                            if cap_txt:
                                return cap_txt
                        m_json_cap = re.search(
                            r'"edge_media_to_caption"\s*:\s*\{"edges"\s*:\s*\[\{"node"\s*:\s*\{"text"\s*:\s*"((?:\\.|[^"\\])+)"',
                            resp.text,
                        )
                        if m_json_cap:
                            try:
                                import json

                                cap_val = json.loads(f'"{m_json_cap.group(1)}"').strip()
                                if cap_val:
                                    return cap_val
                            except Exception:
                                pass

                # Crawler User-Agent fallback for og:description on Instagram post URL
                ig_resp = client.get(
                    url,
                    headers={"User-Agent": "facebookexternalhit/1.1", "Accept-Language": "ja,en;q=0.8"},
                )
                if ig_resp.status_code == 200:
                    for pat in (
                        r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']+)["\']',
                        r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)["\']',
                    ):
                        m_og = re.search(pat, ig_resp.text, re.IGNORECASE)
                        if m_og:
                            val = html.unescape(m_og.group(1)).strip()
                            if val:
                                return val

            resp = client.get(url)
            if resp.status_code == 200:
                body = resp.text
                parts: list[str] = []
                for pat in (
                    r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']',
                    r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']+)["\']',
                    r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)["\']',
                ):
                    m = re.search(pat, body, re.IGNORECASE)
                    if m:
                        val = html.unescape(m.group(1)).strip()
                        if val and val not in parts:
                            parts.append(val)
                if parts:
                    return "\n".join(parts)
    except Exception:
        return ""
    return ""


def _detect_area(text: str) -> str:
    for pref in JAPAN_PREFECTURES:
        short = re.sub(r"(?:都|府|県)$", "", pref["name"])
        if pref["name"] in text or (len(short) >= 2 and short in text):
            return pref["name"]
    for alias, pref_name in AREA_ALIAS_MAP.items():
        if alias in text:
            return pref_name
    return ""


def extract_place_entities(text: str) -> dict[str, str]:
    """Extract address, shop_name, and area from Japanese/SNS post text using NER rules."""
    cleaned = (text or "").strip()
    if not cleaned:
        return {"shop_name": "", "address": "", "area": ""}

    # 1. Address extraction
    address = ""
    m_lbl_addr = _LABEL_ADDR_RE.search(cleaned)
    if m_lbl_addr:
        address = m_lbl_addr.group(1).strip(" 　・|｜")
    if not address:
        m_full = _FULL_ADDR_RE.search(cleaned)
        if m_full:
            address = m_full.group(0).strip()
    if not address:
        m_ward = _WARD_ADDR_RE.search(cleaned)
        if m_ward:
            address = m_ward.group(0).strip()

    # 2. Shop / Place name extraction
    shop_name = ""
    m_lbl_shop = _LABEL_SHOP_RE.search(cleaned)
    if m_lbl_shop:
        shop_name = m_lbl_shop.group(1).strip(" 　・|｜『』「」【】")

    if not shop_name:
        for m_pin in _PIN_LINE_RE.finditer(cleaned):
            cand = m_pin.group(1).strip(" 　・|｜")
            if not cand or cand == address:
                continue
            if _FULL_ADDR_RE.search(cand) or _WARD_ADDR_RE.search(cand) or cand.startswith("〒"):
                continue
            shop_name = cand[:80]
            break

    if not shop_name:
        for m_br in _BRACKET_ENTITY_RE.finditer(cleaned):
            cand = m_br.group(1).strip()
            if cand.lower() in _NOISE_BRACKETS or any(
                nb in cand.lower() for nb in ("保存版", "まとめ", "おすすめ")
            ):
                continue
            shop_name = cand[:80]
            break

    if not shop_name:
        no_hash_text = re.sub(r"[#＃][^\s#＃]+", " ", cleaned)
        m_suf = _SHOP_SUFFIX_RE.search(no_hash_text)
        if m_suf:
            shop_name = m_suf.group(1).strip()

    if not shop_name and address:
        lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
        for idx, ln in enumerate(lines):
            if address in ln and idx > 0:
                prev_ln = re.sub(r"^[📍🏠🏨🍽️☕🍜🍺🚩\s]+", "", lines[idx - 1]).strip()
                if (
                    prev_ln
                    and not prev_ln.startswith(("#", "＃", "@", "＠", "http"))
                    and len(prev_ln) <= 45
                ):
                    shop_name = prev_ln
                    break

    area = _detect_area(f"{address} {shop_name} {cleaned}")
    return {
        "shop_name": shop_name[:120],
        "address": address[:160],
        "area": area,
    }
