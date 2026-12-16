"""Pillow-based photo collage generator supporting multiple SNS templates."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

THEMES: dict[str, dict[str, tuple[int, int, int]]] = {
    "light": {
        "bg": (255, 255, 255),
        "card": (248, 250, 252),
        "text": (15, 23, 42),
        "muted": (100, 116, 139),
        "accent": (16, 185, 129),
    },
    "cream": {
        "bg": (250, 246, 240),
        "card": (255, 255, 255),
        "text": (41, 37, 36),
        "muted": (120, 113, 108),
        "accent": (217, 119, 6),
    },
    "dark": {
        "bg": (24, 24, 27),
        "card": (39, 39, 42),
        "text": (250, 250, 250),
        "muted": (161, 161, 170),
        "accent": (52, 211, 153),
    },
}

FONT_CANDIDATES = [
    "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_CANDIDATES:
        p = Path(path)
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _open_rgb_images(
    image_paths: list[Path] | None,
    limit: int,
    image_bytes_list: list[bytes] | None = None,
) -> list[Image.Image]:
    opened: list[Image.Image] = []
    if image_bytes_list is not None:
        for raw in image_bytes_list[:limit]:
            if not raw:
                continue
            with Image.open(BytesIO(raw)) as img:
                fixed = ImageOps.exif_transpose(img).convert("RGB")
                opened.append(fixed.copy())
        return opened

    for path in (image_paths or [])[:limit]:
        if not path.exists():
            continue
        with Image.open(path) as img:
            fixed = ImageOps.exif_transpose(img).convert("RGB")
            opened.append(fixed.copy())
    return opened


def _draw_header(
    draw: ImageDraw.ImageDraw,
    width: int,
    title: str,
    subtitle: str,
    palette: dict[str, tuple[int, int, int]],
    top_y: int = 38,
) -> None:
    title_font = _load_font(44)
    sub_font = _load_font(24)
    clean_title = title.strip() or "ゆる旅メモリー"
    draw.text((56, top_y), clean_title, fill=palette["text"], font=title_font)
    if subtitle.strip():
        draw.text((56, top_y + 56), subtitle.strip(), fill=palette["muted"], font=sub_font)


def _render_grid(
    images: list[Image.Image],
    title: str,
    subtitle: str,
    palette: dict[str, tuple[int, int, int]],
) -> Image.Image:
    width, height = 1080, 1080
    canvas = Image.new("RGB", (width, height), palette["bg"])
    draw = ImageDraw.Draw(canvas)
    _draw_header(draw, width, title, subtitle, palette, top_y=36)

    margin = 48
    gap = 18
    top_area = 150
    bottom_area = height - 48
    grid_w = width - margin * 2
    grid_h = bottom_area - top_area

    n = len(images)
    if n == 1:
        cols, rows = 1, 1
    elif n == 2:
        cols, rows = 2, 1
    elif n <= 4:
        cols, rows = 2, 2
    elif n <= 6:
        cols, rows = 3, 2
    else:
        cols, rows = 3, 3

    cell_w = (grid_w - gap * (cols - 1)) // cols
    cell_h = (grid_h - gap * (rows - 1)) // rows

    for idx, img in enumerate(images[: cols * rows]):
        r = idx // cols
        c = idx % cols
        x = margin + c * (cell_w + gap)
        y = top_area + r * (cell_h + gap)
        fitted = ImageOps.fit(img, (cell_w, cell_h), method=Image.Resampling.LANCZOS)
        canvas.paste(fitted, (x, y))

    return canvas


def _render_polaroid(
    images: list[Image.Image],
    title: str,
    subtitle: str,
    palette: dict[str, tuple[int, int, int]],
) -> Image.Image:
    width, height = 1080, 1350
    canvas = Image.new("RGB", (width, height), palette["bg"])
    draw = ImageDraw.Draw(canvas)
    _draw_header(draw, width, title, subtitle, palette, top_y=46)

    selected = images[:4]
    margin_x = 56
    gap = 28
    top_y = 175
    bottom_margin = 70

    if len(selected) == 1:
        cols, rows = 1, 1
    elif len(selected) == 2:
        cols, rows = 1, 2
    else:
        cols, rows = 2, 2

    area_w = width - margin_x * 2
    area_h = height - top_y - bottom_margin
    frame_w = (area_w - gap * (cols - 1)) // cols
    frame_h = (area_h - gap * (rows - 1)) // rows

    border = 18
    bottom_lip = 58
    cap_font = _load_font(22)

    for idx, img in enumerate(selected):
        r = idx // cols
        c = idx % cols
        fx = margin_x + c * (frame_w + gap)
        fy = top_y + r * (frame_h + gap)

        # Subtle shadow
        draw.rectangle(
            [fx + 6, fy + 8, fx + frame_w + 6, fy + frame_h + 8],
            fill=(200, 200, 200) if palette["bg"][0] > 100 else (10, 10, 12),
        )
        # Polaroid card frame
        draw.rectangle([fx, fy, fx + frame_w, fy + frame_h], fill=palette["card"])

        photo_w = max(50, frame_w - border * 2)
        photo_h = max(50, frame_h - border - bottom_lip)
        fitted = ImageOps.fit(img, (photo_w, photo_h), method=Image.Resampling.LANCZOS)
        canvas.paste(fitted, (fx + border, fy + border))
        draw.text(
            (fx + border, fy + frame_h - bottom_lip + 16),
            f"#{idx + 1}",
            fill=palette["muted"],
            font=cap_font,
        )

    return canvas


def _render_magazine(
    images: list[Image.Image],
    title: str,
    subtitle: str,
    palette: dict[str, tuple[int, int, int]],
) -> Image.Image:
    width, height = 1080, 1350
    canvas = Image.new("RGB", (width, height), palette["bg"])
    draw = ImageDraw.Draw(canvas)

    margin = 52
    hero_top = 180
    hero_h = 720
    hero_w = width - margin * 2

    _draw_header(draw, width, title, subtitle, palette, top_y=46)
    draw.rectangle([margin, 152, margin + 84, 158], fill=palette["accent"])

    hero = ImageOps.fit(images[0], (hero_w, hero_h), method=Image.Resampling.LANCZOS)
    canvas.paste(hero, (margin, hero_top))

    thumbs = images[1:4]
    if thumbs:
        thumb_top = hero_top + hero_h + 24
        thumb_h = height - thumb_top - 52
        gap = 20
        cols = len(thumbs)
        thumb_w = (hero_w - gap * (cols - 1)) // cols
        for idx, img in enumerate(thumbs):
            tx = margin + idx * (thumb_w + gap)
            fitted = ImageOps.fit(img, (thumb_w, thumb_h), method=Image.Resampling.LANCZOS)
            canvas.paste(fitted, (tx, thumb_top))

    return canvas


def generate_collage(
    image_paths: list[Path] | None = None,
    template: str = "grid",
    title: str = "",
    subtitle: str = "",
    theme: str = "cream",
    image_bytes_list: list[bytes] | None = None,
) -> bytes:
    """Generate a PNG collage from image paths or raw image bytes and return PNG bytes."""
    palette = THEMES.get(theme, THEMES["cream"])
    limit = 9 if template == "grid" else 4
    images = _open_rgb_images(
        image_paths, limit=limit, image_bytes_list=image_bytes_list
    )
    if not images:
        raise ValueError("コラージュに使える画像がありません。")

    if template == "polaroid":
        result = _render_polaroid(images, title, subtitle, palette)
    elif template == "magazine":
        result = _render_magazine(images, title, subtitle, palette)
    else:
        result = _render_grid(images, title, subtitle, palette)

    buf = BytesIO()
    result.save(buf, format="PNG")
    return buf.getvalue()
