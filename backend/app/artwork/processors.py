"""Deterministic, bounded CPU operations on owned artwork bytes."""

import colorsys
import io
import warnings
from collections import deque
from typing import Any

import numpy as np
from PIL import Image, ImageCms, ImageDraw, ImageFilter, ImageOps
from PIL.PngImagePlugin import PngInfo

from app.artwork.contracts import Box, Canvas, LayerSpecV1


class ProcessorError(ValueError):
    pass


def _load(data: bytes) -> Image.Image:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as raw:
                if raw.format not in {"PNG", "JPEG", "WEBP"}:
                    raise ProcessorError("unsupported_mime")
                if max(raw.size) > 9000 or raw.width * raw.height > 81_000_000:
                    raise ProcessorError("image_too_large")
                raw.load()
                image = ImageOps.exif_transpose(raw)
                profile = raw.info.get("icc_profile")
                if profile:
                    alpha = image.convert("RGBA").getchannel("A")
                    converted = ImageCms.profileToProfile(
                        image.convert("RGB"),
                        ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                        ImageCms.createProfile("sRGB"),
                        outputMode="RGB",
                    )
                    assert converted is not None
                    image = converted.convert("RGBA")
                    image.putalpha(alpha)
                return image.convert("RGBA")
    except (
        OSError,
        SyntaxError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        ImageCms.PyCMSError,
    ):
        raise ProcessorError("invalid_image") from None


def _png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    info = PngInfo()
    info.add(b"sRGB", b"\x00")
    image.save(out, format="PNG", compress_level=6, pnginfo=info)
    return out.getvalue()


def inspect_image(data: bytes) -> dict[str, Any]:
    image = _load(data)
    with Image.open(io.BytesIO(data)) as raw:
        mime = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}[str(raw.format)]
    return {
        "width": image.width,
        "height": image.height,
        "mode": "RGBA",
        "mime": mime,
        "has_alpha": np.asarray(image.getchannel("A")).min().item() < 255,
    }


def _size(target: Box | Canvas) -> tuple[int, int]:
    size = (target.w, target.h) if isinstance(target, Box) else (target.width, target.height)
    if max(size) > 9000:
        raise ProcessorError("image_too_large")
    return size


def normalize(
    data: bytes, target: Box | Canvas, fit: str = "cover"
) -> tuple[bytes, dict[str, Any]]:
    image = _load(data)
    w, h = _size(target)
    if fit not in {"cover", "contain"}:
        raise ProcessorError("invalid_fit")
    scale = (max if fit == "cover" else min)(w / image.width, h / image.height)
    resized = image.resize(
        (max(1, round(image.width * scale)), max(1, round(image.height * scale))),
        Image.Resampling.LANCZOS,
    )
    x, y = (resized.width - w) // 2, (resized.height - h) // 2
    result = resized.crop((x, y, x + w, y + h))
    return _png(result), {
        "scale": scale,
        "upscale_ratio": max(1.0, scale),
        "upscaled": scale > 1,
        "crop": [x, y, w, h],
    }


def recolor(
    master_png: bytes,
    target_hex: str,
    *,
    protected_mask: bytes | None = None,
    sat_threshold: float = 0.08,
) -> bytes:
    image = _load(master_png)
    try:
        target = tuple(int(target_hex[i : i + 2], 16) / 255 for i in (1, 3, 5))
        if len(target_hex) != 7 or target_hex[0] != "#":
            raise ValueError()
    except (ValueError, IndexError):
        raise ProcessorError("invalid_color") from None
    hue, saturation, _ = colorsys.rgb_to_hsv(*target)
    original = np.array(image)
    hsv = np.array(image.convert("RGB").convert("HSV"))
    selected = hsv[:, :, 1] > sat_threshold * 255
    if protected_mask is not None:
        mask = _load(protected_mask)
        if mask.size != image.size:
            raise ProcessorError("mask_dimensions")
        selected &= np.array(mask)[:, :, 3] == 0
    hsv[:, :, 0][selected] = round(hue * 255)
    hsv[:, :, 1][selected] = np.rint(hsv[:, :, 1][selected] * saturation).astype(np.uint8)
    rgb = np.array(Image.frombytes("HSV", image.size, hsv.tobytes()).convert("RGB"))
    # Preserve perceived luminance as well as silhouette; unchanged pixels are copied exactly.
    weights = np.array([0.2126, 0.7152, 0.0722])
    old_luma = original[:, :, :3] @ weights
    new_luma = rgb @ weights
    chroma = rgb.astype(float) - new_luma[:, :, None]
    # Compress chroma into the RGB gamut around the original luminance, rather
    # than clipping channels (which would change luminance).
    positive = np.maximum(chroma.max(axis=2), 1e-9)
    negative = np.maximum(-chroma.min(axis=2), 1e-9)
    factor = np.minimum(1, np.minimum((255 - old_luma) / positive, old_luma / negative))
    adjusted = np.clip(old_luma[:, :, None] + factor[:, :, None] * chroma, 0, 255)
    original[:, :, :3][selected] = np.rint(adjusted[selected]).astype(np.uint8)
    return _png(Image.fromarray(original))


def photo_mask(box: Box, shape: str, corner_radius: int = 0) -> bytes:
    w, h = _size(box)
    factor = 4
    alpha = Image.new("L", (w * factor, h * factor))
    draw = ImageDraw.Draw(alpha)
    bounds = (0, 0, w * factor - 1, h * factor - 1)
    if shape == "rect":
        draw.rectangle(bounds, fill=255)
    elif shape == "ellipse":
        draw.ellipse(bounds, fill=255)
    elif shape == "rounded_rect":
        draw.rounded_rectangle(bounds, radius=corner_radius * factor, fill=255)
    else:
        raise ProcessorError("invalid_mask_shape")
    result = Image.new("RGBA", (w, h), "white")
    result.putalpha(alpha.resize((w, h), Image.Resampling.LANCZOS))
    return _png(result)


GUIDE_GREY = (150, 150, 150)


GUIDE_INSET = 0.04  # slots are drawn slightly inset so touching slots stay separate


def guide_slot_boxes(
    box: Box, slots: list[Box], long_side: int = 1024
) -> list[tuple[int, int, int, int]]:
    """Drawn slot rectangles (x, y, w, h) in guide pixels, left to right."""
    scale = long_side / max(box.w, box.h)
    out = []
    for slot in slots:
        dx, dy = slot.w * GUIDE_INSET, slot.h * GUIDE_INSET
        x0, y0 = (slot.x - box.x + dx) * scale, (slot.y - box.y + dy) * scale
        out.append(
            (
                round(x0),
                round(y0),
                round((slot.w - 2 * dx) * scale),
                round((slot.h - 2 * dy) * scale),
            )
        )
    return sorted(out, key=lambda b: (b[0] + b[2] / 2, b[1]))


def photo_guide(box: Box, slots: list[tuple[Box, str, int]], long_side: int = 1024) -> bytes:
    """Layout guide for Muse: white canvas of the layer box with flat grey photo slots."""
    scale = long_side / max(box.w, box.h)
    w, h = max(1, round(box.w * scale)), max(1, round(box.h * scale))
    image = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(image)
    for slot, shape, radius in slots:
        (x0, y0, sw, sh) = guide_slot_boxes(box, [slot], long_side)[0]
        bounds = (x0, y0, x0 + sw, y0 + sh)
        if shape == "ellipse":
            draw.ellipse(bounds, fill=GUIDE_GREY)
        elif shape == "rounded_rect":
            draw.rounded_rectangle(bounds, radius=radius * scale, fill=GUIDE_GREY)
        else:
            draw.rectangle(bounds, fill=GUIDE_GREY)
    return _png(image)


def remove_flat_background(
    png: bytes,
    *,
    seeds: str = "edges",
    extra_seed_boxes: list[Box] | None = None,
    tolerance: float = 20,
    feather_px: int = 1,
) -> tuple[bytes, dict[str, Any]]:
    image = _load(png)
    arr = np.array(image)
    rgb = arr[:, :, :3].astype(float)
    h, w = arr.shape[:2]
    edge = np.concatenate((rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]))
    bg = np.median(edge, axis=0)
    if seeds != "edges" or tolerance < 0 or not 0 <= feather_px <= 2:
        raise ProcessorError("invalid_background_params")
    if np.max(np.abs(edge - bg)) > tolerance:
        raise ProcessorError("ambiguous_background")
    eligible = np.max(np.abs(rgb - bg), axis=2) <= tolerance
    removed = np.zeros((h, w), dtype=bool)
    queue = deque(
        [(x, 0) for x in range(w)]
        + [(x, h - 1) for x in range(w)]
        + [(0, y) for y in range(h)]
        + [(w - 1, y) for y in range(h)]
    )
    for box in extra_seed_boxes or []:
        if box.x + box.w > w or box.y + box.h > h:
            raise ProcessorError("seed_box_dimensions")
        queue.extend(
            (x, y) for y in range(box.y, box.y + box.h) for x in range(box.x, box.x + box.w)
        )
    while queue:
        x, y = queue.popleft()
        if not (0 <= x < w and 0 <= y < h) or removed[y, x] or not eligible[y, x]:
            continue
        removed[y, x] = True
        queue.extend(((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)))
    ratio = float(removed.mean())
    if not 0.05 <= ratio <= 0.95:
        raise ProcessorError("ambiguous_background")
    alpha = Image.fromarray(np.where(removed, 0, 255).astype(np.uint8))
    if feather_px:
        alpha = alpha.filter(ImageFilter.GaussianBlur(feather_px / 2))
    coverage = np.array(alpha).astype(float) / 255
    fractional = (coverage > 0) & (coverage < 1)
    unmatted = (rgb - (1 - coverage[:, :, None]) * bg) / np.maximum(coverage[:, :, None], 1 / 255)
    arr[:, :, :3][fractional] = np.clip(unmatted[fractional], 0, 255).astype(np.uint8)
    arr[:, :, 3] = np.minimum(arr[:, :, 3], np.array(alpha))
    return _png(Image.fromarray(arr)), {"removed_fraction": ratio, "background_rgb": bg.tolist()}


def align(png: bytes, box: Box) -> tuple[bytes, dict[str, Any]]:
    image = _load(png)
    bounds = image.getchannel("A").getbbox()
    if bounds is None:
        raise ProcessorError("empty_alpha")
    data, meta = normalize(_png(image.crop(bounds)), box, fit="contain")
    return data, {**meta, "alpha_bbox": list(bounds)}


def layout_text(layer: LayerSpecV1) -> dict[str, Any]:
    if layer.type != "text" or not layer.box or not layer.font_id or not layer.max_length:
        raise ProcessorError("invalid_text_layer")
    return layer.model_dump(mode="json", exclude_none=True)
