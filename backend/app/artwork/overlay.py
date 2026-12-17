"""Register owned character edits and extract overlays using the approved M7 prototype."""

import io
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image

from app.artwork.processors import GUIDE_GREY, ProcessorError, _load, _png

GUIDE_GREY_BGR = tuple(reversed(GUIDE_GREY))

Array = NDArray[Any]
DEFAULTS: dict[str, Any] = {
    "hair_hole_fraction": 0.004,
    "hair_face_delta_e": 12.0,
    "delta_e": {"hair": 30.0, "glasses": 30.0, "top": 9.0, "bottom": 9.0},
    "default_delta_e": 30.0,
    "min_inliers": 40,
    "min_inlier_ratio": 0.3,
    "min_fraction": 0.001,
    "max_fraction": 0.45,
    "lowe_ratio": 0.75,
    "ransac_px": 3.0,
    "green_hue": (45, 80),
    "green_saturation": 120,
    "green_value": 90,
    "hair_sample_pixels": 500,
    "hair_color_distance": 30,
    "hair_white_lightness": 94,
    "hair_white_chroma": 4,
    "component_canvas_fraction": 0.0005,
    "component_largest_fraction": 0.08,
    "background_min_channel": 238,
    "metric_white_lightness": 96,
}
SIFT_FACTORY = vars(cv2).get("SIFT_create")
HAS_SIFT = callable(SIFT_FACTORY)
if callable(SIFT_FACTORY):
    try:
        SIFT_FACTORY()
    except cv2.error:
        HAS_SIFT = False


def _bgr(data: bytes) -> Array:
    return cv2.cvtColor(np.asarray(_load(data).convert("RGB")), cv2.COLOR_RGB2BGR)


def _mask(data: bytes, shape: tuple[int, ...] | None = None) -> Array:
    loaded = _load(data)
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


def register(base_png: bytes, edit_png: bytes) -> tuple[Array, dict[str, Any]]:
    base, edit = _bgr(base_png), _bgr(edit_png)
    if min(*base.shape[:2], *edit.shape[:2]) < 4:
        raise ProcessorError("align_failed")
    g1, g2 = (cv2.cvtColor(i, cv2.COLOR_BGR2GRAY) for i in (base, edit))
    factory = getattr(cv2, "SIFT_create" if HAS_SIFT else "ORB_create")
    detector = factory(nfeatures=6000 if HAS_SIFT else 8000)
    norm = cv2.NORM_L2 if HAS_SIFT else cv2.NORM_HAMMING
    k1, d1 = detector.detectAndCompute(g1, None)
    k2, d2 = detector.detectAndCompute(g2, None)
    if d1 is None or d2 is None or len(d1) < 2 or len(d2) < 2:
        raise ProcessorError("align_failed")
    pairs = cv2.BFMatcher(norm).knnMatch(d2, d1, k=2)
    good = [
        m
        for m, n in (p for p in pairs if len(p) == 2)
        if m.distance < DEFAULTS["lowe_ratio"] * n.distance
    ]
    if len(good) < 3:
        raise ProcessorError("align_failed")
    src = np.asarray([k2[m.queryIdx].pt for m in good], dtype=np.float32)
    dst = np.asarray([k1[m.trainIdx].pt for m in good], dtype=np.float32)
    matrix, inl = cv2.estimateAffinePartial2D(
        src, dst, method=cv2.RANSAC, ransacReprojThreshold=DEFAULTS["ransac_px"]
    )
    inliers = int(inl.sum()) if inl is not None else 0
    ratio = inliers / len(good)
    if matrix is None or inliers < DEFAULTS["min_inliers"] or ratio < DEFAULTS["min_inlier_ratio"]:
        raise ProcessorError("align_failed")
    a = cv2.resize(g1, None, fx=0.5, fy=0.5).astype(np.float32) / 255
    b = cv2.resize(g2, None, fx=0.5, fy=0.5).astype(np.float32) / 255
    warp: Array = matrix.astype(np.float32).copy()
    warp[:, 2] *= 0.5
    ecc = None
    try:
        ecc, warp = cv2.findTransformECC(
            a,
            b,
            cv2.invertAffineTransform(warp).astype(np.float32),
            cv2.MOTION_AFFINE,
            (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 100, 1e-5),
            np.ones_like(a, dtype=np.uint8),
            5,
        )
        matrix = np.asarray(cv2.invertAffineTransform(warp), dtype=np.float32)
        matrix[:, 2] = matrix[:, 2] / 0.5
    except cv2.error:
        pass
    h, w = base.shape[:2]
    warped = cv2.warpAffine(
        edit,
        matrix,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )
    return warped, {
        "matches": len(good),
        "inliers": inliers,
        "inlier_ratio": ratio,
        "ecc": None if ecc is None else float(ecc),
    }


def region_mask(base_png: bytes, probe_png: bytes) -> bytes:
    warped, _ = register(base_png, probe_png)
    hsv = cv2.cvtColor(warped, cv2.COLOR_BGR2HSV)
    green: Array = (
        (hsv[..., 0] > DEFAULTS["green_hue"][0])
        & (hsv[..., 0] < DEFAULTS["green_hue"][1])
        & (hsv[..., 1] > DEFAULTS["green_saturation"])
        & (hsv[..., 2] > DEFAULTS["green_value"])
    ).astype(np.uint8)
    green = cv2.morphologyEx(green, cv2.MORPH_CLOSE, _kernel(5))
    return _png(Image.fromarray(green * 255))


def _fill(mask: Array) -> Array:
    height, width = mask.shape
    flood = mask.copy() * 255
    cv2.floodFill(flood, np.zeros((height + 2, width + 2), np.uint8), (0, 0), 128)
    result: Array = ((flood == 255) | (flood == 0)).astype(np.uint8)
    return result


def face_regions(skin_mask: bytes) -> tuple[Array, Array]:
    skin = _mask(skin_mask)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(skin)
    face = np.zeros_like(skin)
    candidates = [i for i in range(1, n) if stats[i, cv2.CC_STAT_TOP] < skin.shape[0] * 0.5]
    if candidates:
        face[labels == max(candidates, key=lambda i: stats[i, cv2.CC_STAT_AREA])] = 1
    filled = _fill(face)
    return filled, filled & (1 - face)


def _face_hull(skin_mask: bytes) -> Array:
    face, _ = face_regions(skin_mask)
    hull = np.zeros_like(face)
    points = cv2.findNonZero(face)
    if points is not None:
        cv2.fillConvexPoly(hull, cv2.convexHull(points), 1)
    return hull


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


def matte_rgba(
    bgr: Array, keep: Array, background: tuple[int, int, int] = (255, 255, 255)
) -> bytes:
    """Soft-edged layer: guided-filter alpha, edge colours freed from the white backdrop.

    Muse draws on a known white background, so an edge pixel is ``alpha * F + (1 - alpha) * B``
    with B white; solving for F removes the pale halo a plain cut leaves around hair.
    """
    # Backdrop seen through a gap inside the part (between legs under a hem) is not pigment.
    keep = keep * (1 - _enclosed_backdrop(bgr, (keep > 0) & (bgr.min(axis=2) > 238)))
    alpha = guided_alpha(bgr, keep)
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).astype(np.float32)
    back = np.array(background, np.float32)
    edge = (alpha > 0.02) & (alpha < 0.98)
    a = np.maximum(alpha[edge], 0.15)[..., None]
    rgb[edge] = np.clip((rgb[edge] - back * (1 - a)) / a, 0, 255)
    # Background showing through a gap is not pigment.
    alpha[(alpha < 0.98) & (cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) > 246)] = 0.0
    return _png(
        Image.fromarray(
            np.dstack([rgb.astype(np.uint8), np.clip(alpha * 255, 0, 255).astype(np.uint8)])
        )
    )


def _fill_small_holes(mask: Array, max_area: float) -> Array:
    """Fill holes enclosed by the mask that are small (strand gaps), never the face."""
    holes = (_fill(mask) > 0) & (mask == 0)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(holes.astype(np.uint8))
    out = mask.copy()
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] <= max_area:
            out[labels == i] = 1
    return out


def extract_overlay(
    base_png: bytes,
    edit_png: bytes,
    *,
    part_kind: str,
    zone_box_px: tuple[int, int, int, int],
    hair_mask: bytes,
    skin_mask: bytes,
    old_part_mask: bytes | None = None,
    new_part_mask: bytes | None = None,
) -> tuple[bytes, dict[str, Any]]:
    base = _bgr(base_png)
    warped, metrics = register(base_png, edit_png)
    lab1, lab2 = (
        cv2.GaussianBlur(cv2.cvtColor(i.astype(np.float32) / 255, cv2.COLOR_BGR2LAB), (5, 5), 0)
        for i in (base, warped)
    )
    delta = np.sqrt(((lab1 - lab2) ** 2).sum(axis=2))
    h, w = delta.shape
    x, y, width, height = zone_box_px
    if min(x, y) < 0 or min(width, height) < 1 or x + width > w or y + height > h:
        raise ProcessorError("invalid_part_zone")
    zone = np.zeros((h, w), np.uint8)
    zone[y : y + height, x : x + width] = 1
    thresholds = DEFAULTS["delta_e"]
    assert isinstance(thresholds, dict)
    garment = part_kind not in {"hair", "glasses", "accessory", "skin", "eyes"}
    fallback = thresholds["top"] if garment else DEFAULTS["default_delta_e"]
    limit = float(thresholds.get(part_kind, fallback) or 9.0)
    m: Array = ((delta > limit) & (zone > 0)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, _kernel(3))
    skin, hair = _mask(skin_mask, base.shape), _mask(hair_mask, base.shape)
    # The base cutout removes the old hair plus a small ring; hair layers cover both.
    old_hair: Array = cv2.dilate(hair, _kernel(9))
    probed = _mask(new_part_mask, base.shape) if new_part_mask is not None else None
    if part_kind == "hair" and probed is not None and probed.mean() > DEFAULTS["min_fraction"]:
        # Exact hair of this edit (green probe), plus the old hair area cut from the base
        # so no hole is left where the base hair was.
        white = (
            (lab2[..., 0] > DEFAULTS["hair_white_lightness"])
            & (np.abs(lab2[..., 1]) < DEFAULTS["hair_white_chroma"])
            & (np.abs(lab2[..., 2]) < DEFAULTS["hair_white_chroma"])
        ).astype(np.uint8)
        # Pale forehead skin where the base hair was is not background white.
        # Highlights inside the painted hair are hair; only its rim can be background.
        rim = white * (1 - cv2.erode(probed, _kernel(9)))
        m = ((probed | (old_hair & (1 - _face_hull(skin_mask)))) * zone * (1 - rim)).astype(
            np.uint8
        )
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, _kernel(5))
        m = _fill_small_holes(m, DEFAULTS["hair_hole_fraction"] * m.size)
    elif part_kind == "hair":
        face, features = face_regions(skin_mask)
        outside = m & (1 - face)
        pixels = lab2[outside > 0]
        hair_color = (
            (
                np.sqrt(((lab2 - np.median(pixels, axis=0)) ** 2).sum(axis=2))
                < DEFAULTS["hair_color_distance"]
            ).astype(np.uint8)
            if len(pixels) > DEFAULTS["hair_sample_pixels"]
            else np.ones_like(m)
        )
        # Inside the face: a pixel is hair when it changed and now looks more like the new
        # hair than like the base skin there (light hair on pale skin has a low delta E,
        # while Muse's slight face re-shading must not count). Close strand gaps, but never
        # fill holes: a hairline ring would otherwise swallow the whole face.
        low: Array = (delta > DEFAULTS["hair_face_delta_e"]).astype(np.uint8)
        if len(pixels) > DEFAULTS["hair_sample_pixels"]:
            to_hair = np.sqrt(((lab2 - np.median(pixels, axis=0)) ** 2).sum(axis=2))
            to_base = np.sqrt(((lab2 - lab1) ** 2).sum(axis=2))
            low = low * (to_hair < to_base).astype(np.uint8)
        low = cv2.morphologyEx(low, cv2.MORPH_OPEN, _kernel(3))
        inside: Array = (low * zone * face * (1 - cv2.dilate(features, _kernel(7)))).astype(
            np.uint8
        )
        closed: Array = cv2.morphologyEx(inside, cv2.MORPH_CLOSE, _kernel(9))
        inside = (closed * (1 - cv2.dilate(features, _kernel(5)))).astype(np.uint8)
        m = outside | (m & face & hair_color) | inside
        white = (
            (lab2[..., 0] > DEFAULTS["hair_white_lightness"])
            & (np.abs(lab2[..., 1]) < DEFAULTS["hair_white_chroma"])
            & (np.abs(lab2[..., 2]) < DEFAULTS["hair_white_chroma"])
        )
        m = (m | (old_hair & zone)) & (1 - (white & (old_hair == 0)).astype(np.uint8))
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, _kernel(7))
        m = _fill_small_holes(m, DEFAULTS["hair_hole_fraction"] * m.size)
    elif part_kind == "glasses":
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, _kernel(5))
    elif part_kind not in {"accessory", "skin", "eyes"}:
        # Any garment (top, bottom, shorts, underwear, dress ...).
        m = _fill(cv2.morphologyEx(m, cv2.MORPH_CLOSE, _kernel(15)))
        face, _ = face_regions(skin_mask)
        head: Array = np.maximum(np.maximum(skin, hair), face).astype(np.uint8)
        m = m & (1 - cv2.dilate(head, _kernel(9)))
        if old_part_mask is not None:
            # The new garment covers the base's fitted underlayer where it is drawn. Where
            # the edit shows only background, nothing is painted: the base underlayer stays
            # visible instead of a white patch hiding it.
            old = _mask(old_part_mask, base.shape) & (1 - head)
            drawn = (cv2.cvtColor(warped, cv2.COLOR_BGR2GRAY) < 240).astype(np.uint8)
            m = m | (old & zone & drawn)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(m)
    keep = np.zeros_like(m)
    if n > 1:
        largest = stats[1:, cv2.CC_STAT_AREA].max()
        for i in range(1, n):
            if stats[i, cv2.CC_STAT_AREA] >= max(
                DEFAULTS["component_canvas_fraction"] * h * w,
                DEFAULTS["component_largest_fraction"] * largest,
            ):
                keep[labels == i] = 1
    fraction = float(keep.mean())
    if fraction < DEFAULTS["min_fraction"]:
        raise ProcessorError("overlay_empty")
    if fraction > DEFAULTS["max_fraction"]:
        raise ProcessorError("overlay_too_large")
    outside_de = delta[
        (keep == 0)
        & ~(
            (lab1[..., 0] > DEFAULTS["metric_white_lightness"])
            & (lab2[..., 0] > DEFAULTS["metric_white_lightness"])
        )
    ]
    metrics.update(
        mask_fraction=fraction,
        mean_de_outside_mask=float(outside_de.mean()) if outside_de.size else 0.0,
        p95_de_outside_mask=float(np.percentile(outside_de, 95)) if outside_de.size else 0.0,
    )
    return matte_rgba(warped, keep), metrics


def _enclosed_backdrop(bgr: Array, candidates: Array, min_area: float = 1e-4) -> Array:
    """Backdrop seen through a gap (between two people, under an arm), not reachable from
    the corners. Muse's backdrop is flat pure white; white pigment always carries shading,
    so only near-255, texture-free areas count."""
    out = np.zeros(candidates.shape, np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(candidates.astype(np.uint8))
    floor = max(16, int(min_area * candidates.size))
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] < floor:
            continue
        pixels = bgr[labels == i].astype(np.float32)
        if pixels.mean() >= 252 and float(pixels.std(axis=0).max()) < 4.0:
            out[labels == i] = 1
    return out


def cutout_silhouette(png: bytes, min_piece: float = 0.005) -> tuple[bytes, dict[str, Any]]:
    """Print file for a blank cut along the design: the white backdrop around the art
    becomes transparent (the cutter follows the alpha outline).

    Negative space enclosed by the art stays: the cutter never cuts it out, so it prints
    as drawn. Loose specks smaller than ``min_piece`` of the art are dropped (they would
    be cut off as separate scraps); larger separate pieces are kept and counted for QA.
    """
    bgr = _bgr(png)
    h, w = bgr.shape[:2]
    flood = (bgr.min(axis=2) > DEFAULTS["background_min_channel"]).astype(np.uint8) * 255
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


def base_cutout(base_png: bytes, hair_mask: bytes, skin_mask: bytes | None = None) -> bytes:
    base = _bgr(base_png)
    h, w = base.shape[:2]
    flood = (base.min(axis=2) > DEFAULTS["background_min_channel"]).astype(np.uint8) * 255
    for x, y in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        if flood[y, x] == 255:
            cv2.floodFill(flood, None, (x, y), 128)
    background = (flood == 128).astype(np.uint8)
    background |= _enclosed_backdrop(base, flood == 255)
    removed: Array = cv2.dilate(_mask(hair_mask, base.shape), _kernel(5))
    if skin_mask is not None:
        # Very pale skin (e.g. a forehead) can touch the white background: never flood it.
        background &= 1 - cv2.dilate(_mask(skin_mask, base.shape), _kernel(3))
        # Old hair inside the face outline (a fringe) becomes skin, not a hole: a new
        # hairstyle that shows the forehead then needs nothing from the hair layer there.
        patch = (removed * _face_hull(skin_mask)).astype(np.uint8)
        if patch.any():
            # Fill with the forehead's own skin tone and feather it in (inpainting pulls
            # in hair and background colours).
            skin = _mask(skin_mask, base.shape)
            ys, _xs = np.nonzero(skin * _face_hull(skin_mask))
            top = ys.min() + (ys.max() - ys.min()) * 0.35 if len(ys) else 0
            rows = np.arange(base.shape[0])[:, None] < top
            sample = base[(skin > 0) & rows]
            if len(sample) > 50:
                tone = np.median(sample, axis=0)
                weight = cv2.GaussianBlur(
                    cv2.dilate(patch, _kernel(5)).astype(np.float32), (0, 0), 3
                )[..., None]
                weight = np.maximum(weight, patch[..., None].astype(np.float32))
                base = (base * (1 - weight) + tone * weight).astype(np.uint8)
            removed = (removed * (1 - patch)).astype(np.uint8)
    keep = (1 - background) & (1 - removed)
    return _rgba(base, keep, 1.0)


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


def region_layer(base_png: bytes, mask: bytes) -> bytes:
    base = _bgr(base_png)
    return _rgba(base, _mask(mask, base.shape), 1.2)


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
