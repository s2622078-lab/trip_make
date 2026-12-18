"""Deterministic text & URL parsers for bookings and wish items."""

from __future__ import annotations

import re
from urllib.parse import unquote, urlparse

from backend.services.exif_geo import JAPAN_PREFECTURES
from backend.services.sns_ner import (
    detect_sns_platform,
    extract_place_entities,
    fetch_sns_post_text,
)

URL_RE = re.compile(r"https?://[^\s<>\"'\]\)」』]+")

BOOKING_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("新幹線", ("新幹線", "えきねっと", "スマートex", "smart-ex", "smartex", "jr-central", "shinkansen", "のぞみ", "ひかり", "はやぶさ")),
    ("飛行機", ("航空", "飛行機", "フライト", "flight", "ana", "jal", "peach", "jetstar", "skymark", "skyscanner", "airasia", "便")),
    ("宿", ("ホテル", "旅館", "宿", "民宿", "ゲストハウス", "チェックイン", "チェックアウト", "泊", "楽天トラベル", "じゃらん", "airbnb", "booking.com", "agoda", "hotel", "inn")),
    ("食事", ("レストラン", "ディナー", "ランチ", "食べログ", "ホットペッパー", "一休レストラン", "ぐるなび", "席のみ", "コース")),
]

DATE_PATTERNS = [
    re.compile(r"(20\d{2})[/\-年](\d{1,2})[/\-月](\d{1,2})日?"),
]

PRICE_PATTERNS = [
    re.compile(r"(?:合計|お支払い金額|請求額|料金|運賃|総額|金額)[^\d¥￥]{0,12}[¥￥]?\s*([\d,]+)\s*円?"),
    re.compile(r"[¥￥]\s*([\d,]+)"),
    re.compile(r"([\d,]+)\s*円"),
    re.compile(r"JPY\s*([\d,]+)", re.IGNORECASE),
]

TITLE_LINE_PATTERNS = [
    re.compile(r"(?:ホテル名|施設名|宿泊施設|店舗名|便名|列車名|商品名|予約内容|件名)[:：]\s*(.+)"),
]


def _extract_first_url(text: str) -> str:
    match = URL_RE.search(text)
    return match.group(0).rstrip(".,;)") if match else ""


def _detect_booking_type(text_lower: str, url: str) -> str:
    combined = f"{text_lower} {url.lower()}"
    for btype, keywords in BOOKING_KEYWORDS:
        if any(kw in combined for kw in keywords):
            return btype
    return "その他"


def _extract_date(text: str) -> str | None:
    for pattern in DATE_PATTERNS:
        match = pattern.search(text)
        if match:
            year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
            if 1 <= month <= 12 and 1 <= day <= 31:
                return f"{year:04d}-{month:02d}-{day:02d}"
    return None


def _extract_price(text: str) -> int | None:
    for pattern in PRICE_PATTERNS:
        for match in pattern.finditer(text):
            digits = match.group(1).replace(",", "")
            if digits.isdigit():
                val = int(digits)
                if val > 0:
                    return val
    return None


def parse_booking_text(text: str) -> dict:
    """Extract booking fields from a pasted confirmation email or URL."""
    cleaned = text.strip()
    url = _extract_first_url(cleaned)
    btype = _detect_booking_type(cleaned.lower(), url)
    parsed_date = _extract_date(cleaned)
    cost = _extract_price(cleaned)

    title = ""
    for line in cleaned.splitlines():
        s = line.strip()
        if not s:
            continue
        for pat in TITLE_LINE_PATTERNS:
            m = pat.search(s)
            if m:
                title = m.group(1).strip()[:120]
                break
        if title:
            break

    if not title:
        for line in cleaned.splitlines():
            s = line.strip()
            if not s or s.startswith("http"):
                continue
            # Use the first meaningful non-URL line as a title candidate
            without_url = URL_RE.sub("", s).strip(" -|｜:：")
            if len(without_url) >= 2:
                title = without_url[:120]
                break

    if not title and url:
        parsed = urlparse(url)
        title = parsed.netloc or "予約"

    if not title:
        title = f"{btype}の予約"

    memo_lines = [line.strip() for line in cleaned.splitlines() if line.strip() and line.strip() != url]
    memo = "\n".join(memo_lines[:4])[:400] if len(cleaned) > len(title) else ""

    return {
        "type": btype,
        "title": title,
        "cost": cost,
        "booking_url": url,
        "date": parsed_date,
        "memo": memo,
    }


def _detect_area_from_text(text: str) -> str:
    for pref in JAPAN_PREFECTURES:
        short = pref["name"].rstrip("都府県")
        if pref["name"] in text or (len(short) >= 2 and short in text):
            return pref["name"]
    return ""


def parse_wish_share_text(text: str, *, transport=None) -> dict:
    """Extract spot/shop name, address, URL, and area from X/Instagram/Maps share text."""
    cleaned = text.strip()
    url = _extract_first_url(cleaned)
    platform = detect_sns_platform(url)

    # Remove URL from text to see if share text already carries a human title/caption
    remainder = URL_RE.sub("", cleaned).strip(" \n\r\t-・|｜『』「」")

    fetched_post = ""
    if url and platform in ("X", "Instagram", "Web"):
        fetched_post = fetch_sns_post_text(url, transport=transport)

    analysis_text = "\n".join(part for part in (remainder, fetched_post) if part).strip()
    entities = extract_place_entities(analysis_text)

    name = entities["shop_name"]
    if not name and remainder:
        first_line = next((ln.strip() for ln in remainder.splitlines() if ln.strip()), "")
        name = first_line[:120]

    # Fallback: parse Google Maps /place/<NAME>/ segment
    if not name and url:
        parsed = urlparse(url)
        place_match = re.search(r"/maps/place/([^/]+)", parsed.path)
        if place_match:
            name = unquote(place_match.group(1)).replace("+", " ").strip()[:120]
        elif parsed.netloc:
            name = parsed.netloc

    if not name:
        name = "気になるスポット"

    area = entities["area"] or _detect_area_from_text(f"{cleaned} {name}")
    return {
        "name": name,
        "url": url,
        "area": area,
        "address": entities["address"],
        "shop_name": entities["shop_name"] or name,
        "post_text": fetched_post[:2200] if fetched_post else remainder[:2200],
        "source_platform": platform,
    }
