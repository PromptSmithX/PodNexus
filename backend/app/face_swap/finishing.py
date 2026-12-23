"""Finishing pipeline: separation, background removal, text, print/white PNG, and mockup."""

from io import BytesIO
from typing import Any

import numpy as np
import structlog
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.artwork.composer import font_path
from app.artwork.fonts_registry import APPROVED_FONTS, font_catalogue
from app.artwork.processors import remove_flat_background, resize_rgba
from app.face_swap.mockup_base import render_mockup
from app.storage import ObjectStore, content_key

log = structlog.get_logger()

SEPARATION_PROMPT = (
    "Keep only the main printed design; make everything else a flat solid #00FF00 green "
    "background with no shadows, gradients, or extra objects."
)


def clamp_box(box: dict[str, Any]) -> dict[str, int]:
    """Clamp a 0-1000 box so it lies fully inside the canvas."""
    x = min(max(round(float(box["x"])), 0), 999)
    y = min(max(round(float(box["y"])), 0), 999)
    w = min(max(round(float(box["w"])), 1), 1000 - x)
    h = min(max(round(float(box["h"])), 1), 1000 - y)
    return {"x": x, "y": y, "w": w, "h": h}


def _parse_float(val: Any) -> float | None:
    if isinstance(val, int | float):
        return float(val)
    if isinstance(val, str):
        try:
            return float(val.strip())
        except ValueError:
            return None
    return None


def largest_size_inches(physical_spec: dict[str, Any] | None) -> float:
    """Return the largest size variant in inches (default 4.0)."""
    if not physical_spec:
        return 4.0
    variants = physical_spec.get("size_variants") or []
    best = 0.0
    for v in variants:
        if not isinstance(v, dict):
            continue
        val = _parse_float(v.get("value_raw") if v.get("value_raw") is not None else v.get("value"))
        if val is not None and val > 0:
            unit = str(v.get("unit_raw") or v.get("unit") or "in").strip().lower()
            inches = val / 25.4 if unit == "mm" else val / 2.54 if unit == "cm" else val
            best = max(best, inches)
        for mm_key in ("width_mm", "height_mm", "diameter_mm"):
            mm = _parse_float(v.get(mm_key))
            if mm is not None and mm > 0:
                best = max(best, mm / 25.4)
    return best if best > 0 else 4.0


def _resolve_font(font_id: str | None, size: int) -> ImageFont.FreeTypeFont:
    chosen = font_id if font_id and font_id in APPROVED_FONTS else font_catalogue()[0]["id"]
    return ImageFont.truetype(str(font_path(chosen)), size=size)


def draw_fitted_name(
    img: Image.Image,
    name_text: str,
    text_box: dict[str, int] | None,
    font_name: str | None,
    color_hex: str | None,
) -> Image.Image:
    """Draw name_text centred inside text_box (0-1000 coords), fitting font size to box."""
    if not name_text.strip():
        return img
    out = img.copy()
    box = clamp_box(text_box or {"x": 200, "y": 800, "w": 600, "h": 120})
    bx = int(box["x"] * out.width / 1000)
    by = int(box["y"] * out.height / 1000)
    bw = max(1, int(box["w"] * out.width / 1000))
    bh = max(1, int(box["h"] * out.height / 1000))

    draw = ImageDraw.Draw(out)
    chosen_font = _resolve_font(font_name, max(12, bh))
    for size in range(max(12, bh), 7, -2):
        candidate = _resolve_font(font_name, size)
        bbox = draw.textbbox((0, 0), name_text, font=candidate)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        if tw <= bw and th <= bh:
            chosen_font = candidate
            break

    bbox = draw.textbbox((0, 0), name_text, font=chosen_font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = bx + (bw - tw) // 2 - bbox[0]
    ty = by + (bh - th) // 2 - bbox[1]
    draw.text((tx, ty), name_text, font=chosen_font, fill=color_hex or "#000000")
    return out


def _is_chroma_green(bg_rgb: list[float] | None) -> bool:
    if not bg_rgb or len(bg_rgb) < 3:
        return False
    r, g, b = float(bg_rgb[0]), float(bg_rgb[1]), float(bg_rgb[2])
    return g > 180.0 and r < 90.0 and b < 90.0


def _remove_enclosed_key_holes(
    rgba: Image.Image,
    bg_rgb: list[float] | None,
    *,
    tolerance: float = 20.0,
    feather_px: int = 1,
) -> Image.Image:
    """Clear enclosed chroma-green key holes (e.g. ornament hanging holes) that edge flood-fill misses."""
    if not _is_chroma_green(bg_rgb):
        return rgba
    assert bg_rgb is not None
    bg = np.array(bg_rgb[:3], dtype=float)
    arr = np.array(rgba.convert("RGBA"))
    rgb = arr[:, :, :3].astype(float)
    match = (arr[:, :, 3] > 0) & (np.max(np.abs(rgb - bg), axis=2) <= tolerance)
    if not match.any():
        return rgba
    alpha = Image.fromarray(np.where(match, 0, 255).astype(np.uint8))
    if feather_px:
        alpha = alpha.filter(ImageFilter.GaussianBlur(feather_px / 2))
        alpha = Image.fromarray(np.where(match, 0, np.array(alpha)).astype(np.uint8))
    alpha_arr = np.array(alpha)
    coverage = alpha_arr.astype(float) / 255.0
    fractional = (coverage > 0) & (coverage < 1)
    if fractional.any():
        unmatted = (rgb - (1 - coverage[:, :, None]) * bg) / np.maximum(
            coverage[:, :, None], 1 / 255.0
        )
        arr[:, :, :3][fractional] = np.clip(unmatted[fractional], 0, 255).astype(np.uint8)
    arr[:, :, 3] = np.minimum(arr[:, :, 3], alpha_arr)
    return Image.fromarray(arr)


def build_print_and_white(
    separated_bytes: bytes,
    *,
    name_text: str | None = None,
    text_box: dict[str, int] | None = None,
    font_name: str | None = None,
    text_color_hex: str | None = None,
    inches: float = 4.0,
) -> tuple[bytes, bytes, dict[str, Any]]:
    """Remove green background, trim, draw name, scale to 300 DPI, and build white ink layer."""
    cleaned_bytes, bg_info = remove_flat_background(separated_bytes)
    with Image.open(BytesIO(cleaned_bytes)) as raw:
        rgba = raw.convert("RGBA")
    rgba = _remove_enclosed_key_holes(rgba, bg_info.get("background_rgb"))

    if name_text:
        rgba = draw_fitted_name(rgba, name_text, text_box, font_name, text_color_hex)

    bbox = rgba.getbbox()
    if bbox:
        rgba = rgba.crop(bbox)

    target_long = max(1, round(inches * 300))
    w, h = rgba.size
    if w >= h:
        new_w = target_long
        new_h = max(1, round(h * target_long / w))
    else:
        new_h = target_long
        new_w = max(1, round(w * target_long / h))
    print_img = resize_rgba(rgba, (new_w, new_h))

    print_buf = BytesIO()
    print_img.save(print_buf, format="PNG", dpi=(300, 300))
    print_bytes = print_buf.getvalue()

    alpha = print_img.getchannel("A")
    white_img = Image.new("RGBA", print_img.size, (255, 255, 255, 0))
    white_img.putalpha(alpha)
    white_buf = BytesIO()
    white_img.save(white_buf, format="PNG", dpi=(300, 300))
    white_bytes = white_buf.getvalue()

    meta = {"w": new_w, "h": new_h, "dpi": 300, "inches": inches}
    return print_bytes, white_bytes, meta


def finish_face_swap_outputs(
    store: ObjectStore,
    separated_bytes: bytes,
    *,
    name_text: str | None = None,
    text_box: dict[str, int] | None = None,
    font_name: str | None = None,
    text_color_hex: str | None = None,
    inches: float = 4.0,
    mockup_files: dict[str, Any] | None = None,
) -> tuple[str, str, str | None, dict[str, Any]]:
    """Build print, white, and optional mockup PNGs, store them, and return their keys + meta."""
    print_bytes, white_bytes, meta = build_print_and_white(
        separated_bytes,
        name_text=name_text,
        text_box=text_box,
        font_name=font_name,
        text_color_hex=text_color_hex,
        inches=inches,
    )
    print_key = content_key(print_bytes)
    store.put(print_key, print_bytes)
    white_key = content_key(white_bytes)
    store.put(white_key, white_bytes)

    mockup_key: str | None = None
    if mockup_files and mockup_files.get("base_key") and mockup_files.get("files"):
        try:
            mockup_bytes = render_mockup(store, mockup_files, print_bytes)
            mockup_key = content_key(mockup_bytes)
            store.put(mockup_key, mockup_bytes)
        except Exception as exc:
            log.warning("face_swap_mockup_render_failed", error=str(exc))

    return print_key, white_key, mockup_key, meta
