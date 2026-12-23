"""Pixel helpers for printable layers: empty layers, recolors, cut outlines and guides."""

import io
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image

from app.artwork.processors import GUIDE_GREY, ProcessorError, _load, _png

GUIDE_GREY_BGR = tuple(reversed(GUIDE_GREY))

Array = NDArray[Any]
# A pixel this bright in every channel is the white backdrop of a flat print.
BACKGROUND_MIN_CHANNEL = 238


def _bgr(data: bytes) -> Array:
    return cv2.cvtColor(np.asarray(_load(data).convert("RGB")), cv2.COLOR_RGB2BGR)


def _mask(data: bytes, shape: tuple[int, ...] | None = None) -> Array:
    loaded = _load(data)
    if shape is not None and loaded.size != (shape[1], shape[0]):
        # A mask at another size is scaled onto the target instead of failing the option.
        loaded = loaded.resize((shape[1], shape[0]), Image.Resampling.NEAREST)
    image = loaded.convert("L")
    result = (np.asarray(image) > 127).astype(np.uint8)
    if "A" in loaded.getbands():
        # A transparent pixel is never part of a mask, whatever colour it carries.
        result &= (np.asarray(loaded.getchannel("A")) > 127).astype(np.uint8)
    if shape is not None and result.shape != shape[:2]:
        raise ProcessorError("mask_dimensions")
    return result


def _kernel(size: int) -> Array:
    return np.ones((size, size), np.uint8)


def _rgba(bgr: Array, keep: Array, sigma: float) -> bytes:
    alpha = np.clip(cv2.GaussianBlur(keep.astype(np.float32), (0, 0), sigma), 0, 1)
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).astype(np.float32)
    # Remove white halo on translucent edge pixels so black/white matte QA stays clean.
    near_white_bg = (keep == 0) & (rgb.min(axis=2) > 235) & (alpha < 0.8)
    alpha[near_white_bg] = 0.0
    halo = (alpha > 0) & (alpha < 0.78) & (rgb.mean(axis=2) > 240)
    if halo.any():
        a = np.maximum(alpha[halo], 0.25)[..., None]
        rgb[halo] = np.clip((rgb[halo] - 255.0 * (1.0 - a)) / a, 0.0, 255.0)
    # Any remaining translucent pixel that is still pure near-white is edge halo, not pigment.
    alpha[(alpha > 0) & (alpha < 0.785) & (rgb.mean(axis=2) > 244)] = 0.0
    return _png(
        Image.fromarray(
            np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), (alpha * 255).astype(np.uint8)])
        )
    )


def _box(image: Array, radius: int) -> Array:
    return cv2.boxFilter(image, -1, (2 * radius + 1, 2 * radius + 1), borderType=cv2.BORDER_REFLECT)


def guided_alpha(bgr: Array, keep: Array, radius: int | None = None, eps: float = 1e-4) -> Array:
    """Soft alpha from a hard mask, following the image's own edges (guided filter).

    Strands of hair and soft painted edges get partial alpha instead of a stair-stepped
    cut. Pixels well inside the mask stay opaque; pixels away from it stay transparent.
    """
    h, w = keep.shape
    r = radius or max(2, round(min(h, w) * 0.006))
    guide = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
    p = keep.astype(np.float32)
    mean_i, mean_p = _box(guide, r), _box(p, r)
    var_i = _box(guide * guide, r) - mean_i * mean_i
    cov_ip = _box(guide * p, r) - mean_i * mean_p
    a = cov_ip / (var_i + eps)
    b = mean_p - a * mean_i
    q = np.clip(_box(a, r) * guide + _box(b, r), 0, 1)
    inner = cv2.erode(keep, _kernel(2 * r + 1))
    band = cv2.dilate(keep, _kernel(2 * r + 1))
    alpha: Array = np.where(inner > 0, 1.0, np.where(band > 0, q, 0.0)).astype(np.float32)
    return alpha


def cutout_silhouette(png: bytes, min_piece: float = 0.005) -> tuple[bytes, dict[str, Any]]:
    """Print file for a blank cut along the design: the white backdrop around the art
    becomes transparent (the cutter follows the alpha outline).

    Negative space enclosed by the art stays: the cutter never cuts it out, so it prints
    as drawn. Loose specks smaller than ``min_piece`` of the art are dropped (they would
    be cut off as separate scraps); larger separate pieces are kept and counted for QA.
    """
    bgr = _bgr(png)
    h, w = bgr.shape[:2]
    flood = (bgr.min(axis=2) > BACKGROUND_MIN_CHANNEL).astype(np.uint8) * 255
    border = [(x, y) for x in range(0, w, max(1, w // 64)) for y in (0, h - 1)] + [
        (x, y) for y in range(0, h, max(1, h // 64)) for x in (0, w - 1)
    ]
    for x, y in border:
        if flood[y, x] == 255:
            cv2.floodFill(flood, None, (x, y), 128)
    keep = (flood != 128).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(keep)
    areas = stats[1:, cv2.CC_STAT_AREA] if n > 1 else np.zeros(0, np.int64)
    total = int(areas.sum())
    pieces = [i + 1 for i, area in enumerate(areas) if total and area >= min_piece * total]
    specks = len(areas) - len(pieces)
    keep = np.isin(labels, pieces).astype(np.uint8)
    alpha = guided_alpha(bgr, keep)
    alpha[keep == 0] = 0.0
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).astype(np.float32)
    edge = (alpha > 0.02) & (alpha < 0.98)
    a = np.maximum(alpha[edge], 0.15)[..., None]
    # Edge pixels are art blended with the white backdrop: un-mix so no pale halo remains.
    rgb[edge] = np.clip((rgb[edge] - 255.0 * (1 - a)) / a, 0, 255)
    out = _png(
        Image.fromarray(
            np.dstack([rgb.astype(np.uint8), np.clip(alpha * 255, 0, 255).astype(np.uint8)])
        )
    )
    return out, {
        "pieces": len(pieces),
        "specks_dropped": specks,
        "coverage": round(float(keep.mean()), 4),
    }


# Shares of the canvas side: a thin even white rim like printed acrylic, and a hanging tab
# about 9% wide with a ~3.5% hole, the proportions of a real ornament or keychain.
CUT_RIM = 0.012
TAB_RADIUS = 0.045
HOLE_RADIUS = 0.42  # of the tab radius
CUT_MARGIN = 0.01


def _disk(shape: tuple[int, int], cx: float, cy: float, r: float) -> Array:
    yy, xx = np.ogrid[: shape[0], : shape[1]]
    return ((xx - cx) ** 2 + (yy - cy) ** 2 <= r * r).astype(np.uint8)


def finish_cut_shape(png: bytes, *, hanging: bool) -> tuple[bytes, dict[str, Any]]:
    """The cut outline of a shaped blank, made by code so it is always clean: an even white
    rim around the art and, for hanging items, one round tab with a hole at the top centre,
    merged into the outline with a smooth fillet. The art is scaled down when it has no
    room for them."""
    image = Image.open(io.BytesIO(png)).convert("RGBA")
    rgba = np.array(image)
    h, w = rgba.shape[:2]
    side = max(h, w)
    rim = max(2, round(CUT_RIM * side))
    radius = max(6, round(TAB_RADIUS * side)) if hanging else 0
    margin = max(2, round(CUT_MARGIN * side))
    solid = rgba[:, :, 3] > 127
    if not solid.any():
        return png, {"finished": False}
    ys, xs = np.nonzero(solid)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    top_room = margin + rim + (round(1.45 * radius) if hanging else 0)
    room_w = w - 2 * (margin + rim)
    room_h = h - top_room - margin - rim
    scale = min(1.0, room_w / (x1 - x0), room_h / (y1 - y0))
    moved: tuple[float, float, float] = (1.0, 0.0, 0.0)
    if scale < 1.0 or y0 < top_room or x0 < margin + rim or x1 > w - margin - rim:
        # Re-place the art inside the free area (scaled down when needed).
        art = image.crop((int(x0), int(y0), int(x1), int(y1)))
        size = (max(1, round(art.width * scale)), max(1, round(art.height * scale)))
        art = art.resize(size, Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (w, h))
        left = (w - size[0]) // 2
        top = top_room + max(0, (room_h - size[1]) // 2)
        canvas.alpha_composite(art, (left, top))
        # Where a point of the input lands: p * scale + offset (for measured text).
        moved = (scale, left - float(x0) * scale, top - float(y0) * scale)
        rgba = np.array(canvas)
        solid = rgba[:, :, 3] > 127
        ys, xs = np.nonzero(solid)
        x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    shape = solid.astype(np.uint8)
    details: dict[str, Any] = {
        "finished": True,
        "scale": round(scale, 3),
        "rim_px": rim,
        "transform": [round(v, 4) for v in moved],
    }
    hole = np.zeros_like(shape)
    if hanging:
        # The tab hangs at the art's horizontal centre of mass so the item hangs level; it
        # sits on the highest point within a narrow band there.
        centre = float(xs.mean())
        reach = max(2, round(0.06 * (x1 - x0)))
        band = range(int(centre) - reach, int(centre) + reach + 1)
        tops = {x: int(np.argmax(solid[:, x])) for x in band if 0 <= x < w and solid[:, x].any()}
        if tops:
            highest = min(tops.values())
            near = [x for x, y in tops.items() if y <= highest + 0.01 * side]
            cx = float(min(near, key=lambda x: abs(x - centre)))
            cy = float(tops[int(cx)]) - 0.55 * radius
            tab = _disk(shape.shape, cx, cy, radius)
            union = np.maximum(shape, tab)
            # A smooth fillet where the tab meets the art, only around the tab.
            closed = cv2.morphologyEx(
                union,
                cv2.MORPH_CLOSE,
                cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (radius | 1,) * 2),
            )
            near_tab = _disk(shape.shape, cx, cy, 2.2 * radius)
            shape = np.where(near_tab > 0, closed, union).astype(np.uint8)
            hole = _disk(shape.shape, cx, cy - 0.12 * radius, HOLE_RADIUS * radius)
            details.update(tab_center=[round(cx), round(cy)], tab_radius_px=radius)
    outline = cv2.dilate(shape, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * rim + 1,) * 2))
    outline = outline * (1 - hole)
    # Anti-aliased edge: a light blur of the binary outline.
    soft = cv2.GaussianBlur(outline.astype(np.float32), (0, 0), max(0.8, side / 2400))
    soft = np.clip(np.maximum(soft, outline * (soft > 0.5)), 0, 1)
    soft[hole > 0] = 0.0
    backing = Image.fromarray(
        np.dstack([np.full((h, w, 3), 255, np.uint8), (soft * 255).astype(np.uint8)])
    )
    art_layer = Image.fromarray(rgba)
    art_arr = np.array(art_layer)
    art_arr[:, :, 3] = (art_arr[:, :, 3] * (1 - hole)).astype(np.uint8)
    backing.alpha_composite(Image.fromarray(art_arr))
    return _png(backing), details


def recolor_lab(
    png: bytes,
    target_hex: str,
    *,
    detail: float = 0.35,
    protected_mask: bytes | None = None,
) -> bytes:
    """Recolor a transparent part toward ``target_hex`` in Lab, keeping its shading."""
    image = _load(png).convert("RGBA")
    rgba = np.asarray(image).copy()
    alpha = rgba[..., 3] > 16
    if protected_mask is not None:
        alpha = alpha & (_mask(protected_mask, rgba.shape) == 0)
    if not alpha.any():
        return _png(image)
    try:
        rgb_t: Array = np.array(
            [[[int(target_hex[i : i + 2], 16) for i in (1, 3, 5)]]], dtype=np.float32
        )
    except (ValueError, IndexError):
        raise ProcessorError("invalid_color") from None
    lab = cv2.cvtColor(rgba[..., :3].astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    target = cv2.cvtColor(rgb_t / 255, cv2.COLOR_RGB2LAB)[0, 0]
    mean = lab[alpha].mean(axis=0)
    out = lab.copy()
    out[..., 0] = np.clip(lab[..., 0] + (target[0] - mean[0]) * 0.85, 0, 100)
    out[..., 1:] = target[1:] + (lab[..., 1:] - mean[1:]) * detail
    rgb = np.clip(cv2.cvtColor(out, cv2.COLOR_LAB2RGB) * 255, 0, 255).astype(np.uint8)
    rgba[..., :3][alpha] = rgb[alpha]
    return _png(Image.fromarray(rgba))


def empty_layer(base_png: bytes) -> bytes:
    """A fully transparent layer the size of the base (for "none" options)."""
    base = _bgr(base_png)
    return _rgba(np.zeros_like(base), np.zeros(base.shape[:2], np.uint8), 0.5)


def _grey_slots(
    rgb: Array, tolerance: int = 22, min_fraction: float = 0.002
) -> list[tuple[int, int, int, int]]:
    """Bounding boxes of flat mid-grey areas (the layout guide's photo slots)."""
    img = rgb.astype(np.int16)
    grey: Array = (
        (np.abs(img - np.array(GUIDE_GREY_BGR, np.int16)).max(axis=2) <= tolerance)
        & (img.max(axis=2) - img.min(axis=2) <= 12)
    ).astype(np.uint8)
    grey = cv2.morphologyEx(grey, cv2.MORPH_OPEN, _kernel(5)).astype(np.uint8)
    n, _, stats, _ = cv2.connectedComponentsWithStats(grey)
    h, w = grey.shape
    boxes = [
        (int(stats[i, 0]), int(stats[i, 1]), int(stats[i, 2]), int(stats[i, 3]))
        for i in range(1, n)
        if stats[i, cv2.CC_STAT_AREA] >= min_fraction * h * w
    ]
    return sorted(boxes, key=lambda b: (b[0] + b[2] / 2, b[1]))


def _merge_overlapping(
    boxes: list[tuple[int, int, int, int]],
) -> list[tuple[int, int, int, int]]:
    """Overlapping slots are drawn as one grey area, so they are matched as one."""
    merged: list[list[int]] = []
    for x, y, w, h in sorted(boxes):
        for m in merged:
            if x < m[0] + m[2] and m[0] < x + w and y < m[1] + m[3] and m[1] < y + h:
                x1, y1 = max(m[0] + m[2], x + w), max(m[1] + m[3], y + h)
                m[0], m[1] = min(m[0], x), min(m[1], y)
                m[2], m[3] = x1 - m[0], y1 - m[1]
                break
        else:
            merged.append([x, y, w, h])
    return sorted(((m[0], m[1], m[2], m[3]) for m in merged), key=lambda b: (b[0] + b[2] / 2, b[1]))


def fit_to_guide(
    art_png: bytes, guide_png: bytes, want: list[tuple[int, int, int, int]]
) -> tuple[bytes, dict[str, Any]]:
    """Move/scale the drawn art so its grey photo slots land exactly on the guide's slots."""
    guide, art = _bgr(guide_png), _bgr(art_png)
    gh, gw = guide.shape[:2]
    art = cv2.resize(art, (gw, round(art.shape[0] * gw / art.shape[1])))
    got = _grey_slots(art)
    want = _merge_overlapping(want)
    if not want:
        return _png(Image.open(io.BytesIO(art_png))), {"slots": 0}
    if len(got) < len(want):
        raise ProcessorError("guide_slots_missing")
    # Keep the largest drawn slots, in left-to-right order, one per guide slot.
    got = sorted(
        sorted(got, key=lambda b: b[2] * b[3], reverse=True)[: len(want)],
        key=lambda b: (b[0] + b[2] / 2, b[1]),
    )
    src = np.array(
        [[x, y] for b in got for x, y in ((b[0], b[1]), (b[0] + b[2], b[1] + b[3]))], np.float32
    )
    dst = np.array(
        [[x, y] for b in want for x, y in ((b[0], b[1]), (b[0] + b[2], b[1] + b[3]))], np.float32
    )
    # Uniform scale + translation (no distortion), least squares over slot corners.
    sc, dc = src.mean(axis=0), dst.mean(axis=0)
    spread = max(float(((src - sc) ** 2).sum()), 1e-6)
    scale = float(np.sqrt(float(((dst - dc) ** 2).sum()) / spread))
    if not 0.5 <= scale <= 2.0:
        raise ProcessorError("guide_slots_missing")
    shift = dc - scale * sc
    matrix = np.array([[scale, 0, shift[0]], [0, scale, shift[1]]], np.float32)
    edge = np.median(np.concatenate([art[0], art[-1], art[:, 0], art[:, -1]]), axis=0)
    warped = cv2.warpAffine(
        art, matrix, (gw, gh), borderMode=cv2.BORDER_CONSTANT, borderValue=[float(v) for v in edge]
    )
    rgb = cv2.cvtColor(warped, cv2.COLOR_BGR2RGB)
    return _png(Image.fromarray(rgb)), {"slots": len(want), "scale": round(scale, 3)}
