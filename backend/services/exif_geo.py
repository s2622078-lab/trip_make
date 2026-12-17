"""EXIF GPS/timestamp extraction and Japan 47-prefecture detection."""

from __future__ import annotations

import math
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import ExifTags, Image, ImageOps

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIF_SUPPORTED = True
except ImportError:  # pragma: no cover
    HEIF_SUPPORTED = False


def convert_heic_to_jpeg(
    raw_bytes: bytes, orig_name: str, *, quality: int = 90
) -> tuple[bytes, str, str, str]:
    """Convert HEIC/HEIF image bytes to JPEG while preserving orientation and EXIF."""
    if not HEIF_SUPPORTED:
        raise ValueError("HEIC変換ライブラリ (pillow-heif) が利用できません。")
    with Image.open(BytesIO(raw_bytes)) as img:
        exif_bytes = img.info.get("exif")
        transposed = ImageOps.exif_transpose(img)
        if transposed.mode != "RGB":
            transposed = transposed.convert("RGB")
        out = BytesIO()
        save_kwargs: dict[str, Any] = {"format": "JPEG", "quality": quality}
        if exif_bytes:
            save_kwargs["exif"] = exif_bytes
        transposed.save(out, **save_kwargs)
    stem = Path(orig_name).stem or "photo"
    return out.getvalue(), ".jpg", "image/jpeg", f"{stem}.jpg"

# All 47 Japanese prefectures with representative centroid and bounding box.
JAPAN_PREFECTURES: list[dict[str, Any]] = [
    {"code": "JP-01", "name": "北海道", "region_group": "北海道・東北", "lat": 43.0642, "lon": 141.3469, "bbox": (41.35, 45.56, 139.33, 145.82)},
    {"code": "JP-02", "name": "青森県", "region_group": "北海道・東北", "lat": 40.8244, "lon": 140.7400, "bbox": (40.21, 41.56, 139.49, 141.69)},
    {"code": "JP-03", "name": "岩手県", "region_group": "北海道・東北", "lat": 39.7036, "lon": 141.1527, "bbox": (38.74, 40.45, 140.65, 142.08)},
    {"code": "JP-04", "name": "宮城県", "region_group": "北海道・東北", "lat": 38.2688, "lon": 140.8721, "bbox": (37.77, 39.01, 140.27, 141.68)},
    {"code": "JP-05", "name": "秋田県", "region_group": "北海道・東北", "lat": 39.7186, "lon": 140.1024, "bbox": (38.87, 40.51, 139.69, 140.99)},
    {"code": "JP-06", "name": "山形県", "region_group": "北海道・東北", "lat": 38.2404, "lon": 140.3636, "bbox": (37.73, 39.21, 139.52, 140.65)},
    {"code": "JP-07", "name": "福島県", "region_group": "北海道・東北", "lat": 37.7503, "lon": 140.4676, "bbox": (36.79, 37.98, 139.16, 141.05)},
    {"code": "JP-08", "name": "茨城県", "region_group": "関東", "lat": 36.3418, "lon": 140.4468, "bbox": (35.73, 36.95, 139.68, 140.86)},
    {"code": "JP-09", "name": "栃木県", "region_group": "関東", "lat": 36.5657, "lon": 139.8836, "bbox": (36.19, 37.16, 139.32, 140.30)},
    {"code": "JP-10", "name": "群馬県", "region_group": "関東", "lat": 36.3912, "lon": 139.0608, "bbox": (35.98, 37.06, 138.39, 139.67)},
    {"code": "JP-11", "name": "埼玉県", "region_group": "関東", "lat": 35.8574, "lon": 139.6489, "bbox": (35.75, 36.29, 138.71, 139.90)},
    {"code": "JP-12", "name": "千葉県", "region_group": "関東", "lat": 35.6046, "lon": 140.1233, "bbox": (34.89, 36.11, 139.74, 140.89)},
    {"code": "JP-13", "name": "東京都", "region_group": "関東", "lat": 35.6812, "lon": 139.7671, "bbox": (35.48, 35.90, 138.94, 139.92)},
    {"code": "JP-14", "name": "神奈川県", "region_group": "関東", "lat": 35.4478, "lon": 139.6425, "bbox": (35.12, 35.68, 138.91, 139.84)},
    {"code": "JP-15", "name": "新潟県", "region_group": "中部", "lat": 37.9026, "lon": 139.0236, "bbox": (36.73, 38.56, 137.63, 139.90)},
    {"code": "JP-16", "name": "富山県", "region_group": "中部", "lat": 36.6953, "lon": 137.2113, "bbox": (36.27, 36.99, 136.76, 137.76)},
    {"code": "JP-17", "name": "石川県", "region_group": "中部", "lat": 36.5947, "lon": 136.6256, "bbox": (36.06, 37.55, 136.24, 137.37)},
    {"code": "JP-18", "name": "福井県", "region_group": "中部", "lat": 36.0652, "lon": 136.2216, "bbox": (35.43, 36.30, 135.44, 136.84)},
    {"code": "JP-19", "name": "山梨県", "region_group": "中部", "lat": 35.6642, "lon": 138.5684, "bbox": (35.16, 35.98, 138.18, 139.14)},
    {"code": "JP-20", "name": "長野県", "region_group": "中部", "lat": 36.6513, "lon": 138.1810, "bbox": (35.19, 37.03, 137.32, 138.75)},
    {"code": "JP-21", "name": "岐阜県", "region_group": "中部", "lat": 35.3912, "lon": 136.7223, "bbox": (35.13, 36.47, 136.27, 137.65)},
    {"code": "JP-22", "name": "静岡県", "region_group": "中部", "lat": 34.9769, "lon": 138.3831, "bbox": (34.57, 35.65, 137.47, 139.18)},
    {"code": "JP-23", "name": "愛知県", "region_group": "中部", "lat": 35.1802, "lon": 136.9066, "bbox": (34.57, 35.43, 136.67, 137.84)},
    {"code": "JP-24", "name": "三重県", "region_group": "近畿", "lat": 34.7303, "lon": 136.5086, "bbox": (33.72, 35.26, 135.85, 136.99)},
    {"code": "JP-25", "name": "滋賀県", "region_group": "近畿", "lat": 35.0045, "lon": 135.8686, "bbox": (34.79, 35.71, 135.76, 136.46)},
    {"code": "JP-26", "name": "京都府", "region_group": "近畿", "lat": 35.0116, "lon": 135.7681, "bbox": (34.70, 35.78, 134.85, 136.06)},
    {"code": "JP-27", "name": "大阪府", "region_group": "近畿", "lat": 34.6863, "lon": 135.5200, "bbox": (34.27, 35.05, 135.09, 135.75)},
    {"code": "JP-28", "name": "兵庫県", "region_group": "近畿", "lat": 34.6913, "lon": 135.1830, "bbox": (34.15, 35.68, 134.25, 135.47)},
    {"code": "JP-29", "name": "奈良県", "region_group": "近畿", "lat": 34.6851, "lon": 135.8327, "bbox": (33.86, 34.79, 135.54, 136.23)},
    {"code": "JP-30", "name": "和歌山県", "region_group": "近畿", "lat": 34.2260, "lon": 135.1675, "bbox": (33.43, 34.39, 135.00, 136.02)},
    {"code": "JP-31", "name": "鳥取県", "region_group": "中国・四国", "lat": 35.5039, "lon": 134.2377, "bbox": (35.05, 35.62, 133.13, 134.51)},
    {"code": "JP-32", "name": "島根県", "region_group": "中国・四国", "lat": 35.4723, "lon": 133.0505, "bbox": (34.30, 36.36, 131.66, 133.40)},
    {"code": "JP-33", "name": "岡山県", "region_group": "中国・四国", "lat": 34.6618, "lon": 133.9344, "bbox": (34.29, 35.36, 133.26, 134.42)},
    {"code": "JP-34", "name": "広島県", "region_group": "中国・四国", "lat": 34.3966, "lon": 132.4596, "bbox": (34.03, 35.11, 132.03, 133.48)},
    {"code": "JP-35", "name": "山口県", "region_group": "中国・四国", "lat": 34.1861, "lon": 131.4705, "bbox": (33.71, 34.79, 130.77, 132.49)},
    {"code": "JP-36", "name": "徳島県", "region_group": "中国・四国", "lat": 34.0658, "lon": 134.5593, "bbox": (33.53, 34.26, 133.65, 134.82)},
    {"code": "JP-37", "name": "香川県", "region_group": "中国・四国", "lat": 34.3401, "lon": 134.0434, "bbox": (34.01, 34.56, 133.44, 134.45)},
    {"code": "JP-38", "name": "愛媛県", "region_group": "中国・四国", "lat": 33.8416, "lon": 132.7657, "bbox": (32.89, 34.31, 132.01, 133.69)},
    {"code": "JP-39", "name": "高知県", "region_group": "中国・四国", "lat": 33.5597, "lon": 133.5311, "bbox": (32.70, 33.89, 132.48, 134.32)},
    {"code": "JP-40", "name": "福岡県", "region_group": "九州・沖縄", "lat": 33.6064, "lon": 130.4183, "bbox": (33.00, 34.25, 130.03, 131.19)},
    {"code": "JP-41", "name": "佐賀県", "region_group": "九州・沖縄", "lat": 33.2494, "lon": 130.2988, "bbox": (32.95, 33.62, 129.74, 130.54)},
    {"code": "JP-42", "name": "長崎県", "region_group": "九州・沖縄", "lat": 32.7448, "lon": 129.8737, "bbox": (31.98, 34.72, 128.60, 130.39)},
    {"code": "JP-43", "name": "熊本県", "region_group": "九州・沖縄", "lat": 32.7898, "lon": 130.7417, "bbox": (32.09, 33.20, 129.93, 131.33)},
    {"code": "JP-44", "name": "大分県", "region_group": "九州・沖縄", "lat": 33.2382, "lon": 131.6126, "bbox": (32.71, 33.74, 130.82, 132.09)},
    {"code": "JP-45", "name": "宮崎県", "region_group": "九州・沖縄", "lat": 31.9111, "lon": 131.4239, "bbox": (31.35, 32.84, 130.70, 131.89)},
    {"code": "JP-46", "name": "鹿児島県", "region_group": "九州・沖縄", "lat": 31.5602, "lon": 130.5581, "bbox": (27.00, 32.31, 128.39, 131.21)},
    {"code": "JP-47", "name": "沖縄県", "region_group": "九州・沖縄", "lat": 26.2124, "lon": 127.6809, "bbox": (24.04, 27.89, 122.93, 131.33)},
]

PREFECTURE_BY_CODE: dict[str, dict[str, Any]] = {
    pref["code"]: pref for pref in JAPAN_PREFECTURES
}


def _rational_to_float(val: Any) -> float:
    if isinstance(val, tuple) and len(val) == 2:
        num, den = val
        return float(num) / float(den) if den else 0.0
    return float(val)


def _dms_to_decimal(dms: Any, ref: str) -> float | None:
    try:
        if not dms or len(dms) != 3:
            return None
        deg = _rational_to_float(dms[0])
        minutes = _rational_to_float(dms[1])
        seconds = _rational_to_float(dms[2])
        decimal = deg + minutes / 60.0 + seconds / 3600.0
        if str(ref).upper() in ("S", "W"):
            decimal = -decimal
        return round(decimal, 6)
    except Exception:
        return None


def extract_exif_metadata(image_bytes: bytes) -> dict[str, Any]:
    """Read GPS coordinates and capture timestamp from an image's EXIF data."""
    result: dict[str, Any] = {
        "latitude": None,
        "longitude": None,
        "taken_at": None,
    }
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            exif = img.getexif()
            if not exif:
                return result

            # Capture timestamp: prefer ExifIFD DateTimeOriginal (36867), fallback DateTime (306)
            exif_ifd = exif.get_ifd(ExifTags.IFD.Exif)
            raw_dt = None
            if exif_ifd:
                raw_dt = exif_ifd.get(36867) or exif_ifd.get(36868)
            if not raw_dt:
                raw_dt = exif.get(306)
            if raw_dt:
                dt_str = str(raw_dt).strip().replace("\x00", "")
                if len(dt_str) >= 10 and dt_str[4] == ":" and dt_str[7] == ":":
                    dt_str = f"{dt_str[:4]}-{dt_str[5:7]}-{dt_str[8:]}"
                result["taken_at"] = dt_str

            # GPS coordinates from GPSInfo IFD
            gps_ifd = exif.get_ifd(ExifTags.IFD.GPSInfo)
            if gps_ifd:
                lat = _dms_to_decimal(gps_ifd.get(2), gps_ifd.get(1, "N"))
                lon = _dms_to_decimal(gps_ifd.get(4), gps_ifd.get(3, "E"))
                if lat is not None and lon is not None:
                    result["latitude"] = lat
                    result["longitude"] = lon
    except Exception:
        return result

    return result


def detect_prefecture(lat: float | None, lon: float | None) -> tuple[str, str] | None:
    """Detect the most likely Japanese prefecture from latitude/longitude."""
    if lat is None or lon is None:
        return None
    if not (20.0 <= lat <= 46.0 and 122.0 <= lon <= 154.5):
        return None

    candidates = [
        pref
        for pref in JAPAN_PREFECTURES
        if pref["bbox"][0] <= lat <= pref["bbox"][1]
        and pref["bbox"][2] <= lon <= pref["bbox"][3]
    ]
    pool = candidates if candidates else JAPAN_PREFECTURES

    cos_lat = math.cos(math.radians(lat))

    def dist_sq(pref: dict[str, Any]) -> float:
        dlat = pref["lat"] - lat
        dlon = (pref["lon"] - lon) * cos_lat
        return dlat * dlat + dlon * dlon

    nearest = min(pool, key=dist_sq)
    return nearest["code"], nearest["name"]
