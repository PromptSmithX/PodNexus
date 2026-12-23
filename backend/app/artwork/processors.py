"""Deterministic, bounded CPU operations on owned artwork bytes."""

import colorsys
import io
import warnings
from collections import deque
from typing import Any

import cv2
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


def resize_rgba(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Resize with premultiplied alpha and no ringing.

    Plain Lanczos on a cut-out overshoots at its edge: faint pixels appear around it whose
    colour is the transparent backdrop's (white), i.e. a halo on dark products. Averaging
    premultiplied colour (area filter when shrinking) keeps every edge pixel the colour
    of the pigment next to it.
    """
    if image.mode != "RGBA":
        return image.resize(size, Image.Resampling.LANCZOS)
    rgba = np.asarray(image, np.float32) / 255
    alpha = rgba[..., 3:4]
    premultiplied = np.dstack([rgba[..., :3] * alpha, alpha])
    shrinking = size[0] < image.width or size[1] < image.height
    out = cv2.resize(
        premultiplied, size, interpolation=cv2.INTER_AREA if shrinking else cv2.INTER_CUBIC
    )
    out = np.clip(out, 0, 1)
    a = out[..., 3:4]
    rgb = np.where(a > 1e-4, np.clip(out[..., :3] / np.maximum(a, 1e-4), 0, 1), 0)
    return Image.fromarray(np.dstack([rgb * 255, a * 255]).round().astype(np.uint8))


def normalize(
    data: bytes, target: Box | Canvas, fit: str = "cover"
) -> tuple[bytes, dict[str, Any]]:
    image = _load(data)
    w, h = _size(target)
    if fit not in {"cover", "contain"}:
        raise ProcessorError("invalid_fit")
    scale = (max if fit == "cover" else min)(w / image.width, h / image.height)
    resized = resize_rgba(
        image, (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    )
    x, y = (resized.width - w) // 2, (resized.height - h) // 2
    result = resized.crop((x, y, x + w, y + h))
    return _png(result), {
        "scale": scale,
        "upscale_ratio": max(1.0, scale),
        "upscaled": scale > 1,
        "crop": [x, y, w, h],
    }


def _otsu(gray: np.ndarray) -> float:
    """Otsu threshold (0-255) of an 8-bit luminance array; 127.5 for a flat image."""
    hist = np.bincount(gray.ravel(), minlength=256).astype(float)
    total = hist.sum()
    levels = np.arange(256)
    weight = np.cumsum(hist)
    mean = np.cumsum(hist * levels)
    foreground = total - weight
    valid = (weight > 0) & (foreground > 0)
    if not valid.any():
        return 127.5
    between = np.zeros(256)
    mean_low = mean[valid] / weight[valid]
    mean_high = (mean[-1] - mean[valid]) / foreground[valid]
    between[valid] = weight[valid] * foreground[valid] * (mean_low - mean_high) ** 2
    return float(np.argmax(between))


def mono_engrave(png: bytes, color_hex: str, *, softness: float = 24.0) -> bytes:
    """One-colour engraving: dark pixels become color_hex, light pixels transparent.

    The image is flattened on white (transparent counts as light), thresholded at its Otsu
    luminance (kept within 64-192 so near-flat images behave) and the edge is antialiased
    over +-softness/2 luminance levels. Output alpha is the ink coverage; RGB is color_hex.
    """
    if len(color_hex) != 7 or color_hex[0] != "#":
        raise ProcessorError("invalid_color")
    try:
        rgb = tuple(int(color_hex[i : i + 2], 16) for i in (1, 3, 5))
    except ValueError:
        raise ProcessorError("invalid_color") from None
    image = _load(png)
    flat = Image.new("RGBA", image.size, (255, 255, 255, 255))
    flat.alpha_composite(image)
    gray = np.asarray(flat.convert("L"))
    threshold = min(max(_otsu(gray), 64.0), 192.0)
    coverage = np.clip((threshold + softness / 2 - gray.astype(float)) / softness, 0.0, 1.0)
    out = np.zeros((*gray.shape, 4), dtype=np.uint8)
    out[:, :, :3] = rgb
    out[:, :, 3] = np.rint(coverage * 255).astype(np.uint8)
    return _png(Image.fromarray(out))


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
            # A protect mask drawn at another size still applies: scale it onto the master.
            mask = mask.resize(image.size, Image.Resampling.NEAREST)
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


# recolor_from: hues within FULL_HUE degrees of the source change fully, none past ZERO_HUE.
FULL_HUE, ZERO_HUE = 25.0, 45.0
NEUTRAL_CHROMA = 8.0  # a source colour below this Lab chroma has no usable hue


def _hex_lab(color: str) -> np.ndarray:
    try:
        if len(color) != 7 or color[0] != "#":
            raise ValueError()
        rgb = np.array([[[int(color[i : i + 2], 16) for i in (1, 3, 5)]]], np.float32) / 255
    except (ValueError, IndexError, TypeError):
        raise ProcessorError("invalid_color") from None
    lab: np.ndarray = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)[0, 0]
    return lab


def recolor_from(
    master_png: bytes,
    source_hex: str,
    target_hex: str,
    *,
    protected_mask: bytes | None = None,
    detail: float = 0.5,
) -> bytes:
    """Move the design's main colour (``source_hex``) to ``target_hex``; nothing else.

    Only pixels whose hue is close to the source colour change (soft weight), so other
    colours in the art (a brown ball, green grass, white trims) stay. Lightness moves
    too, piecewise so shading keeps its order: a white target gives a white design.
    A near-neutral source has no hue to select by: the plain ``recolor`` is used.
    """
    source, target = _hex_lab(source_hex), _hex_lab(target_hex)
    if float(np.hypot(source[1], source[2])) < NEUTRAL_CHROMA:
        return recolor(master_png, target_hex, protected_mask=protected_mask)
    image = _load(master_png)
    rgba = np.array(image)
    lab = cv2.cvtColor(rgba[..., :3].astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    big_l, a, b = lab[..., 0], lab[..., 1], lab[..., 2]
    chroma = np.hypot(a, b)
    source_hue = np.degrees(np.arctan2(source[2], source[1]))
    delta = np.abs((np.degrees(np.arctan2(b, a)) - source_hue + 180) % 360 - 180)
    weight = np.clip((ZERO_HUE - delta) / (ZERO_HUE - FULL_HUE), 0, 1)
    weight *= np.clip((chroma - 3) / 5, 0, 1)  # near-neutral pixels keep their colour
    weight *= rgba[..., 3] > 0
    if protected_mask is not None:
        mask = _load(protected_mask)
        if mask.size != image.size:
            # A protect mask drawn at another size still applies: scale it onto the master.
            mask = mask.resize(image.size, Image.Resampling.NEAREST)
        weight *= np.array(mask)[:, :, 3] == 0
    weight = cv2.GaussianBlur(weight.astype(np.float32), (0, 0), 1.2)
    if protected_mask is not None:
        weight *= np.array(mask)[:, :, 3] == 0
    ls, lt = float(np.clip(source[0], 1, 99)), float(target[0])
    moved = np.where(big_l <= ls, big_l * lt / ls, lt + (big_l - ls) * (100 - lt) / (100 - ls))
    out = np.empty_like(lab)
    out[..., 0] = moved
    out[..., 1] = target[1] + (a - source[1]) * detail
    out[..., 2] = target[2] + (b - source[2]) * detail
    rgb = cv2.cvtColor(out, cv2.COLOR_LAB2RGB) * 255
    w = weight[..., None]
    mixed = rgba[..., :3].astype(np.float32) * (1 - w) + rgb * w
    changed = weight > 0
    rgba[..., :3][changed] = np.clip(np.rint(mixed[changed]), 0, 255).astype(np.uint8)
    return _png(Image.fromarray(rgba))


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
        # Soften inward only: a removed backdrop pixel stays fully clear, never a faint halo.
        alpha = Image.fromarray(np.where(removed, 0, np.array(alpha)).astype(np.uint8))
    coverage = np.array(alpha).astype(float) / 255
    fractional = (coverage > 0) & (coverage < 1)
    unmatted = (rgb - (1 - coverage[:, :, None]) * bg) / np.maximum(coverage[:, :, None], 1 / 255)
    arr[:, :, :3][fractional] = np.clip(unmatted[fractional], 0, 255).astype(np.uint8)
    arr[:, :, 3] = np.minimum(arr[:, :, 3], np.array(alpha))
    return _png(Image.fromarray(arr)), {"removed_fraction": ratio, "background_rgb": bg.tolist()}


# A separated element: pixels this far (RGB distance) from the key colour are the element.
KEY_CLEAR = 40.0
KEY_SOLID = 90.0
SEPARATION_MIN_SHARE = 0.001
SEPARATION_MAX_SHARE = 0.60
# The registered element must look like the option image it was lifted from (Lab delta E).
SEPARATION_MAX_DELTA_E = 12.0
ECC_MIN_CC = 0.9
# Holes smaller than this share of the element are filled; larger ones are real openings.
SEPARATION_HOLE_SHARE = 0.03
SHADOW_OPACITY = 0.35


def _lab(rgb: np.ndarray) -> np.ndarray:
    out = cv2.cvtColor(rgb.astype(np.uint8), cv2.COLOR_RGB2LAB).astype(np.float32)
    out[..., 0] *= 100 / 255
    return out


def _spread_colour(rgb: np.ndarray, known: np.ndarray, rounds: int) -> np.ndarray:
    """Fill every pixel outside ``known`` with the colour of the known pixels next to it."""
    known_mask = known.astype(bool)
    known = known.astype(np.float32)
    colour = rgb.astype(np.float32) * known[:, :, None]
    for _ in range(rounds):
        weight = cv2.blur(known, (5, 5))
        spread = cv2.blur(colour, (5, 5)) / np.maximum(weight, 1e-6)[:, :, None]
        take = (known == 0) & (weight > 0)
        colour = np.where(take[:, :, None], spread, colour)
        known = np.where(take, 1.0, known)
    # Pixels no solid colour reached take the average colour, never the key.
    mean = rgb[known_mask].mean(axis=0) if known_mask.any() else np.zeros(3, np.float32)
    return np.where((known == 0)[:, :, None], mean, colour)


def _fill_small_holes(mask: np.ndarray, max_share: float) -> np.ndarray:
    """Fill holes (not reachable from the border) smaller than ``max_share`` of the mask."""
    height, width = mask.shape
    padded = cv2.copyMakeBorder(
        (1 - mask).astype(np.uint8), 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=1
    )
    count, labels, stats, _ = cv2.connectedComponentsWithStats(padded, connectivity=4)
    limit = max_share * max(1, int(mask.sum()))
    out = mask.copy()
    outside = labels[0, 0]
    for index in range(1, count):
        if index != outside and stats[index, cv2.CC_STAT_AREA] <= limit:
            out[labels[1:-1, 1:-1] == index] = 1
    assert out.shape == (height, width)
    return out


def _ecc_register(
    template: np.ndarray,
    source: np.ndarray,
    mask: np.ndarray,
    init: np.ndarray | None = None,
) -> tuple[np.ndarray, float]:
    """Affine ECC (coarse to fine unless ``init`` is given) of ``source`` onto ``template``;
    the INVERSE_MAP warp."""
    warp = np.eye(2, 3, dtype=np.float32) if init is None else init.astype(np.float32)
    levels = 0
    while init is None and min(template.shape) // (2 ** (levels + 1)) >= 128 and levels < 3:
        levels += 1
    cc = 0.0
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6)
    for level in range(levels, -1, -1):
        factor = 2**level
        size = (template.shape[1] // factor, template.shape[0] // factor)
        tpl = cv2.resize(template, size, interpolation=cv2.INTER_AREA)
        src = cv2.resize(source, size, interpolation=cv2.INTER_AREA)
        msk = cv2.resize(mask, size, interpolation=cv2.INTER_NEAREST)
        cc, found = cv2.findTransformECC(tpl, src, warp, cv2.MOTION_AFFINE, crit, msk, 5)
        warp = np.asarray(found, dtype=np.float32)
        if level:
            warp[:, 2] *= 2
    return warp, float(cc)


def _template_register(
    template: np.ndarray, layer_gray: np.ndarray, alpha: np.ndarray
) -> tuple[np.ndarray, float]:
    """Multi-scale masked template match of the element's bbox; the forward warp."""
    ys, xs = np.nonzero(alpha > 128)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    crop = layer_gray[y0:y1, x0:x1]
    crop_mask = (alpha[y0:y1, x0:x1] > 128).astype(np.uint8) * 255
    best = (-1.0, 1.0, 0, 0)
    for factor in np.geomspace(0.5, 2.0, 16):
        w, h = round(crop.shape[1] * factor), round(crop.shape[0] * factor)
        if w < 8 or h < 8 or w > template.shape[1] or h > template.shape[0]:
            continue
        tpl = cv2.resize(crop, (w, h), interpolation=cv2.INTER_AREA)
        msk = cv2.resize(crop_mask, (w, h), interpolation=cv2.INTER_NEAREST)
        score = cv2.matchTemplate(template, tpl, cv2.TM_CCORR_NORMED, mask=msk)
        score = np.nan_to_num(score, nan=-1.0, posinf=-1.0, neginf=-1.0)
        _, top, _, where = cv2.minMaxLoc(score)
        if top > best[0]:
            best = (float(top), float(factor), where[0], where[1])
    top, scale, mx, my = best[0], best[1], best[2], best[3]
    forward = np.array([[scale, 0, mx - scale * x0], [0, scale, my - scale * y0]], dtype=np.float32)
    return forward, top


def contact_shadow(layer_rgba: np.ndarray, option_rgb: np.ndarray) -> np.ndarray:
    """A soft ellipse behind the subject, centred under its lowest rows (same RGBA)."""
    alpha = layer_rgba[:, :, 3]
    solid = alpha > 128
    if not solid.any():
        return layer_rgba
    height, width = alpha.shape
    ys, xs = np.nonzero(solid)
    top, bottom = int(ys.min()), int(ys.max())
    subject_h = bottom - top + 1
    band = ys >= bottom - max(1, round(0.05 * subject_h))
    band_x = xs[band]
    base_w = int(band_x.max() - band_x.min() + 1)
    cx = float(band_x.mean())
    ell_w = max(4.0, 0.9 * base_w)
    ell_h = max(3.0, 0.08 * subject_h)
    cy = bottom - 0.25 * ell_h
    # Colour: the darkest colours of the option image just below the subject, else black.
    below = cv2.dilate(
        solid.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=max(2, round(ell_h))
    )
    ring = (below > 0) & ~solid
    ring[: max(0, bottom - max(1, round(0.05 * subject_h))), :] = False
    colour = np.zeros(3, np.float32)
    if ring.any():
        pixels = option_rgb[ring].astype(np.float32)
        luma = pixels @ np.array([0.299, 0.587, 0.114], np.float32)
        dark = pixels[luma <= np.percentile(luma, 10)]
        colour = dark.mean(axis=0) * 0.6
    canvas = np.zeros((height, width), np.uint8)
    cv2.ellipse(
        canvas,
        (round(cx), round(cy)),
        (max(1, round(ell_w / 2)), max(1, round(ell_h / 2))),
        0,
        0,
        360,
        255,
        -1,
    )
    sigma = max(1.0, 0.25 * ell_h)
    sh_alpha = cv2.GaussianBlur(canvas.astype(np.float32) / 255, (0, 0), sigma) * SHADOW_OPACITY
    a_s = alpha.astype(np.float32) / 255
    out_a = a_s + sh_alpha * (1 - a_s)
    rgb = layer_rgba[:, :, :3].astype(np.float32)
    mixed = (rgb * a_s[:, :, None] + colour * (sh_alpha * (1 - a_s))[:, :, None]) / np.maximum(
        out_a, 1e-6
    )[:, :, None]
    out = np.dstack([np.clip(mixed, 0, 255), np.clip(out_a * 255, 0, 255)]).astype(np.uint8)
    return out


# The element's solid core is compared this far in from its edge (share of its size), where
# resizing and a different backdrop soften the colours; both images are lightly blurred first.
FIDELITY_ERODE_SHARE = 0.015
FIDELITY_BLUR_SIGMA = 1.2


def _affine3(matrix: np.ndarray) -> np.ndarray:
    return np.vstack([np.asarray(matrix, dtype=np.float64), [0.0, 0.0, 1.0]])


def _register_to_base(
    option_rgb: np.ndarray, base_rgb: np.ndarray
) -> tuple[np.ndarray, float, str]:
    """Forward 2x3 warp of the option image onto the base image (ECC affine on the whole
    image, else a multi-scale template match); a differently sized option is scaled first."""
    base_h, base_w = base_rgb.shape[:2]
    option_h, option_w = option_rgb.shape[:2]
    scale = np.array([[base_w / option_w, 0, 0], [0, base_h / option_h, 0]], dtype=np.float64)
    resized = cv2.resize(option_rgb, (base_w, base_h), interpolation=cv2.INTER_AREA)
    template = cv2.cvtColor(base_rgb, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    source = cv2.cvtColor(resized, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    best: tuple[np.ndarray, float, str] | None = None
    try:
        warp, score = _ecc_register(template, source, np.ones(template.shape, np.uint8))
        best = (cv2.invertAffineTransform(warp), score, "ecc")
    except cv2.error:
        pass
    if best is None or best[1] < ECC_MIN_CC:
        forward, score = _template_register(
            template, source, np.full(template.shape, 255, np.uint8)
        )
        if best is None or score > best[1]:
            best = (forward, score, "template")
    forward, score, method = best
    return (_affine3(forward) @ _affine3(scale))[:2], score, method


IDENTITY_PREFERENCE_DE = 3.0


def separate_layer(
    separated_png: bytes,
    option_png: bytes,
    key_hex: str | None = None,
    base_png: bytes | None = None,
    shadow: bool = True,
    accept_mismatch: bool = False,
) -> tuple[bytes, dict[str, Any]]:
    """The element Muse isolated on a flat key colour, as an RGBA layer in place on the option.

    With ``base_png`` the layer is registered one step further, from the option image onto the
    base image (whole-image affine), so it comes out in the base's coordinates and size.
    ``shadow`` adds a soft contact shadow under the element.

    The key background becomes alpha (distance to the key colour), specks are dropped and small
    holes filled, edge colours come from the solid pixels next to them (key spill clamped), and
    the layer is registered (affine ECC, else multi-scale template match) onto the option image
    it was lifted from. A layer that does not look like the option image there is rejected.
    """
    option = _load(option_png)
    width, height = option.size
    option_rgb = np.array(option.convert("RGB"))
    sep_image = _load(separated_png).convert("RGB")
    sep_size = sep_image.size
    if sep_image.size != option.size:
        sep_image = sep_image.resize(option.size, Image.Resampling.LANCZOS)
    sep = np.array(sep_image)
    rgb = sep.astype(np.float32)
    border = np.concatenate((rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]))
    key = np.median(border, axis=0)
    wanted = None
    if key_hex:
        text = key_hex.lstrip("#")
        wanted = np.array([int(text[i : i + 2], 16) for i in (0, 2, 4)], np.float32)
        flat = float(np.mean(np.linalg.norm(border - key, axis=1) < KEY_CLEAR))
        if flat < 0.5 or float(np.linalg.norm(key - wanted)) > 120:
            # Almost no border pixel is near the requested key: Muse returned the image
            # unchanged (or painted another colour), so there is nothing to lift off.
            if float(np.mean(np.linalg.norm(border - wanted, axis=1) < KEY_CLEAR)) < 0.2:
                raise ProcessorError("separation_ignored")
            key = wanted
    dist = np.linalg.norm(rgb - key, axis=2)
    soft = np.clip((dist - KEY_CLEAR) / (KEY_SOLID - KEY_CLEAR), 0, 1)
    solid = (soft >= 0.5).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(solid, connectivity=8)
    if count <= 1:
        raise ProcessorError("separation_empty")
    areas = stats[1:, cv2.CC_STAT_AREA]
    keep = [i + 1 for i, area in enumerate(areas) if area >= 0.02 * areas.max()]
    solid = np.isin(labels, keep).astype(np.uint8)
    solid = _fill_small_holes(solid, SEPARATION_HOLE_SHARE)
    # A hole that is the key colour itself (the gap between an arm and the body) is background.
    solid[dist < KEY_CLEAR] = 0
    # The edge softens inward only: nothing outside the solid mask gains alpha.
    interior = cv2.erode(solid, np.ones((3, 3), np.uint8)) > 0
    alpha = np.where(solid > 0, np.where(interior, 1.0, np.maximum(soft, 0.5)), 0.0)
    share = float((alpha > 0.5).mean())
    if share < SEPARATION_MIN_SHARE:
        raise ProcessorError("separation_empty")
    too_large_warning = round(share, 4) if share > SEPARATION_MAX_SHARE else None
    alpha8 = np.round(alpha * 255).astype(np.uint8)
    # Edge colours come from the solid core; then the key's dominant channels are clamped.
    core = cv2.erode(solid, np.ones((5, 5), np.uint8)) > 0
    if not core.any():
        core = solid > 0
    colour = _spread_colour(rgb, core, 6)
    edge = (alpha8 > 0) & ~core
    # Transparent pixels carry the element's colours too, so resampling never bleeds the key.
    out_rgb = np.where(core[:, :, None], rgb, colour)
    key_high = [c for c in range(3) if key[c] >= 128]
    low = [c for c in range(3) if c not in key_high]
    if low and key_high and len(key_high) < 3:
        # Spill: the key's own channel(s) never exceed the other channels along the edge.
        ceiling = out_rgb[:, :, low].max(axis=2)
        excess = np.maximum(0, out_rgb[:, :, key_high].min(axis=2) - ceiling)
        for c in key_high:
            out_rgb[:, :, c] = np.where(edge, out_rgb[:, :, c] - excess, out_rgb[:, :, c])
    layer = np.dstack([np.clip(out_rgb, 0, 255), alpha8]).astype(np.uint8)
    # Register onto the option image.
    template = cv2.cvtColor(option_rgb, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    source = cv2.cvtColor(sep, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    mask = (alpha8 > 128).astype(np.uint8)
    candidates: list[tuple[np.ndarray, float, str]] = []

    def attempt(
        label: str, mask_in: np.ndarray, init: np.ndarray | None = None
    ) -> np.ndarray | None:
        try:
            warp, score = _ecc_register(template, source, mask_in, init)
        except cv2.error:
            return None
        candidates.append((cv2.invertAffineTransform(warp), score, label))
        return warp

    def warped(forward: np.ndarray) -> np.ndarray:
        return cv2.warpAffine(
            layer,
            forward,
            (width, height),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(0, 0, 0, 0),
        )

    def fidelity(image: np.ndarray) -> np.ndarray:
        """Lab delta E over the element's solid core, at the smaller of the two resolutions,
        both images lightly blurred (the edge differs after any resize)."""
        inside: np.ndarray = (image[:, :, 3] > 200).astype(np.uint8)
        if not inside.any():
            return np.array([255.0])
        rgb_a: np.ndarray = image[:, :, :3]
        rgb_b: np.ndarray = option_rgb
        factor = min(1.0, sep_size[0] / width, sep_size[1] / height)
        if factor < 1.0:
            size = (max(1, round(width * factor)), max(1, round(height * factor)))
            rgb_a = cv2.resize(rgb_a, size, interpolation=cv2.INTER_AREA)
            rgb_b = cv2.resize(rgb_b, size, interpolation=cv2.INTER_AREA)
            inside = cv2.resize(inside, size, interpolation=cv2.INTER_NEAREST)
        extent = float(np.sqrt(max(1, int(inside.sum()))))
        radius = max(2, round(FIDELITY_ERODE_SHARE * extent))
        core: np.ndarray = cv2.erode(inside, np.ones((2 * radius + 1,) * 2, np.uint8)) > 0
        if not core.any():
            core = inside > 0
        blur_a = cv2.GaussianBlur(rgb_a.astype(np.float32), (0, 0), FIDELITY_BLUR_SIGMA)
        blur_b = cv2.GaussianBlur(rgb_b.astype(np.float32), (0, 0), FIDELITY_BLUR_SIGMA)
        distance: np.ndarray = np.linalg.norm(_lab(blur_a) - _lab(blur_b), axis=2)
        result: np.ndarray = distance[core]
        return result

    # The element's edge meets a different backdrop in each image, so the first fit looks only
    # at its interior (the same pixels in both); a fit over the whole element is the second.
    # The best correlation wins.
    margin = max(3, round(0.03 * min(width, height))) * 2 + 1
    inner = cv2.erode(mask, np.ones((margin, margin), np.uint8))
    attempt("ecc_interior", inner if inner.any() else mask)
    attempt("ecc", mask)
    if max((c[1] for c in candidates), default=0.0) < ECC_MIN_CC:
        forward, cc = _template_register(template, source, alpha8)
        candidates.append((forward, cc, "template"))
    # Muse edits keep the reference's framing, so the separation usually sits in place already.
    # Every fit (and no move at all) is judged by how well the element matches the option image
    # there; a correlation peak elsewhere (a repeated texture) never moves it away.
    identity = np.array([[1, 0, 0], [0, 1, 0]], np.float32)
    best_cc = max((c[1] for c in candidates), default=0.0)
    scored: list[tuple[float, np.ndarray, float, str, np.ndarray, np.ndarray]] = []
    for fwd, score, label in [(identity, best_cc, "identity"), *candidates]:
        image = warped(fwd)
        if not (image[:, :, 3] > 200).any():
            continue
        diff = fidelity(image)
        # Ties go to not moving the element.
        bias = -IDENTITY_PREFERENCE_DE if label == "identity" else 0.0
        scored.append((float(np.percentile(diff, 95)) + bias, fwd, score, label, image, diff))
    if not scored:
        raise ProcessorError("separation_empty")
    _, forward, cc, method, registered, delta = min(scored, key=lambda c: c[0])
    p95 = float(np.percentile(delta, 95))
    extra: dict[str, Any] = {}
    if too_large_warning is not None:
        extra["separation_too_large"] = too_large_warning
    if p95 > SEPARATION_MAX_DELTA_E:
        extra["fidelity_warning"] = round(p95, 2)
    shadow_rgb = option_rgb
    if base_png is not None:
        base_rgb = np.array(_load(base_png).convert("RGB"))
        to_base, base_cc, base_method = _register_to_base(option_rgb, base_rgb)
        # One warp from the layer itself: separation -> option -> base.
        total = (_affine3(to_base) @ _affine3(forward))[:2].astype(np.float32)
        registered = cv2.warpAffine(
            layer,
            total,
            (base_rgb.shape[1], base_rgb.shape[0]),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(0, 0, 0, 0),
        )
        if not (registered[:, :, 3] > 200).any():
            raise ProcessorError("separation_empty")
        shadow_rgb = base_rgb
        extra |= {
            "base_cc": round(base_cc, 4),
            "base_method": base_method,
            "base_dx": round(float(to_base[0, 2]), 2),
            "base_dy": round(float(to_base[1, 2]), 2),
        }
    if shadow:
        registered = contact_shadow(registered, shadow_rgb)
    det = float(np.linalg.det(forward[:, :2]))
    details = {
        "dx": round(float(forward[0, 2]), 2),
        "dy": round(float(forward[1, 2]), 2),
        "scale": round(float(np.sqrt(abs(det))), 4),
        "rotation_deg": round(float(np.degrees(np.arctan2(forward[1, 0], forward[0, 0]))), 2),
        "cc": round(cc, 4),
        "method": method,
        "share": round(share, 4),
        "key": "#" + "".join(f"{int(round(float(v))):02x}" for v in key),
        "delta_e_p95": round(p95, 2),
        "shadow": shadow,
        **extra,
    }
    return _png(Image.fromarray(registered)), details


def masked_merge(
    scene_png: bytes, erase_png: bytes, mask_alpha: np.ndarray, grow_px: int, feather_px: int = 3
) -> bytes:
    """The scene at full resolution with the erase edit taken only inside the (grown) mask."""
    scene = _load(scene_png)
    erased = _load(erase_png)
    if erased.size != scene.size:
        erased = erased.resize(scene.size, Image.Resampling.LANCZOS)
    mask = (np.asarray(mask_alpha) > 16).astype(np.uint8) * 255
    if mask.shape != (scene.height, scene.width):
        mask = np.asarray(cv2.resize(mask, scene.size, interpolation=cv2.INTER_NEAREST))
    if grow_px > 0:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow_px + 1,) * 2)
        mask = np.asarray(cv2.dilate(mask, kernel))
    if feather_px > 0:
        mask = np.asarray(cv2.GaussianBlur(mask, (0, 0), feather_px / 2))
    return _png(Image.composite(erased, scene, Image.fromarray(mask)))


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


def detect_variant_sheet(data: bytes) -> dict[str, Any] | None:
    """Detect a generated sheet of several variants (e.g. a 2x2 grid) instead of one design.

    The content mask is the alpha channel, or (opaque images) every pixel that differs from
    the border colour. It is dilated by ~2% of the long side so one design's parts merge,
    then connected components are counted: three or more comparable components (each at
    least 40% of the largest) whose largest covers under 45% of the content bounding box
    is a sheet. Returns details for a sheet, otherwise None.
    """
    image = _load(data)
    scale = 256 / max(image.size)
    if scale < 1:
        image = image.resize(
            (max(1, round(image.width * scale)), max(1, round(image.height * scale))),
            Image.Resampling.BILINEAR,
        )
    rgba = np.asarray(image)
    alpha = rgba[..., 3]
    if (alpha < 250).mean() > 0.01:
        mask = alpha > 32
    else:
        rgb = rgba[..., :3].astype(np.float32)
        edge = max(1, round(0.02 * max(alpha.shape)))
        border = np.concatenate(
            [
                rgb[:edge].reshape(-1, 3),
                rgb[-edge:].reshape(-1, 3),
                rgb[:, :edge].reshape(-1, 3),
                rgb[:, -edge:].reshape(-1, 3),
            ]
        )
        background = np.median(border, axis=0)
        mask = np.linalg.norm(rgb - background, axis=2) > 40
    if not mask.any() or mask.mean() > 0.9:
        return None  # empty, or a full-bleed picture without a plain background
    radius = max(1, round(0.02 * max(mask.shape)))
    kernel = np.ones((2 * radius + 1, 2 * radius + 1), np.uint8)
    merged = cv2.dilate(mask.astype(np.uint8), kernel)
    count, labels = cv2.connectedComponents(merged, connectivity=8)
    areas = np.bincount(labels[mask].astype(np.int64), minlength=count)[1:]
    ys, xs = np.nonzero(mask)
    content_area = float((xs.max() - xs.min() + 1) * (ys.max() - ys.min() + 1))
    largest = float(areas.max())
    comparable = int((areas >= 0.4 * largest).sum())
    if comparable >= 3 and largest < 0.45 * content_area:
        return {"components": comparable, "largest_share": round(largest / content_area, 3)}
    return None
