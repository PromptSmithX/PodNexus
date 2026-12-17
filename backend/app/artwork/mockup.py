"""Realistic product mockups: our layers on a real product photo (pure image math).

All functions take and return bytes or numpy arrays so they stay unit-testable. Photo
arrays are RGB uint8, shape (height, width, 3). Boxes from the planner are integers on a
0-1000 scale of the photo (Gemini answers on that scale even when asked for fractions).
"""

import io
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

MAX_PHOTO_SIDE = 1600
CROP_MARGIN = 0.35
TECHNIQUES = {"printed", "engraved", "embroidered", "embossed", "other"}

Rect = tuple[int, int, int, int]  # x, y, w, h in pixels


class MockupError(ValueError):
    pass


def load_photo(data: bytes, max_side: int = MAX_PHOTO_SIDE) -> np.ndarray:
    """Decode a crawled photo to RGB, upright, at most ``max_side`` on the long side."""
    try:
        with Image.open(io.BytesIO(data)) as raw:
            image = ImageOps.exif_transpose(raw).convert("RGBA")
    except (OSError, SyntaxError, ValueError):
        raise MockupError("invalid_photo") from None
    flat = Image.new("RGB", image.size, (255, 255, 255))
    flat.paste(image, mask=image.getchannel("A"))
    if max(flat.size) > max_side:
        scale = max_side / max(flat.size)
        flat = flat.resize(
            (max(1, round(flat.width * scale)), max(1, round(flat.height * scale))),
            Image.Resampling.LANCZOS,
        )
    return np.asarray(flat, dtype=np.uint8).copy()


def box_to_px(box: dict[str, Any], width: int, height: int) -> Rect:
    """0-1000 box -> pixel rectangle, clamped inside the photo (at least 1 px)."""
    x0 = min(max(round(float(box["x"]) / 1000 * width), 0), width - 1)
    y0 = min(max(round(float(box["y"]) / 1000 * height), 0), height - 1)
    x1 = min(max(round((float(box["x"]) + float(box["w"])) / 1000 * width), x0 + 1), width)
    y1 = min(max(round((float(box["y"]) + float(box["h"])) / 1000 * height), y0 + 1), height)
    return x0, y0, x1 - x0, y1 - y0


def crop_rect(rect: Rect, width: int, height: int, margin: float = CROP_MARGIN) -> Rect:
    """Grow ``rect`` by ``margin`` of its size on each side, clamped to the photo."""
    x, y, w, h = rect
    mx, my = round(w * margin), round(h * margin)
    x0, y0 = max(0, x - mx), max(0, y - my)
    x1, y1 = min(width, x + w + mx), min(height, y + h + my)
    return x0, y0, x1 - x0, y1 - y0


def crop(photo: np.ndarray, rect: Rect) -> np.ndarray:
    x, y, w, h = rect
    return photo[y : y + h, x : x + w].copy()


def encode_png(array: np.ndarray) -> bytes:
    out = io.BytesIO()
    Image.fromarray(array).save(out, "PNG")
    return out.getvalue()


def encode_jpeg(array: np.ndarray, max_side: int = MAX_PHOTO_SIDE, quality: int = 90) -> bytes:
    image = Image.fromarray(array)
    if max(image.size) > max_side:
        image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=quality)
    return out.getvalue()


def _fit_aspect(image: np.ndarray, width: int, height: int) -> np.ndarray:
    """Resize to exactly width x height; centre-crop first when the aspect differs (no stretch)."""
    h, w = image.shape[:2]
    target = width / height
    if abs(w / h - target) / target > 0.03:
        if w / h > target:
            new_w = max(1, round(h * target))
            x = (w - new_w) // 2
            image = image[:, x : x + new_w]
        else:
            new_h = max(1, round(w / target))
            y = (h - new_h) // 2
            image = image[y : y + new_h]
    interpolation = cv2.INTER_AREA if image.shape[1] > width else cv2.INTER_CUBIC
    return cv2.resize(image, (width, height), interpolation=interpolation)


def paste_back(photo: np.ndarray, cleaned: np.ndarray, rect: Rect) -> tuple[np.ndarray, str]:
    """Paste the cleaned crop over ``rect`` of the photo; returns (image, method).

    Poisson blending (seamlessClone) hides the seam; a feathered alpha paste is the fallback
    for tiny crops or when OpenCV rejects the geometry.
    """
    x, y, w, h = rect
    patch = _fit_aspect(cleaned, w, h)
    result = photo.copy()
    if w >= 16 and h >= 16:
        mask = np.zeros((h, w), np.uint8)
        mask[2 : h - 2, 2 : w - 2] = 255
        try:
            blended = cv2.seamlessClone(
                np.ascontiguousarray(patch),
                np.ascontiguousarray(photo),
                mask,
                (x + w // 2, y + h // 2),
                cv2.NORMAL_CLONE,
            )
            return np.asarray(blended, dtype=np.uint8), "seamless_clone"
        except cv2.error:
            pass
    feather = max(1.0, min(w, h) * 0.08)
    inner = np.zeros((h, w), np.float32)
    pad = max(1, round(feather))
    inner[pad : h - pad or None, pad : w - pad or None] = 1.0
    alpha = cv2.GaussianBlur(inner, (0, 0), feather / 2)[..., None]
    region = result[y : y + h, x : x + w].astype(np.float32)
    result[y : y + h, x : x + w] = np.clip(region * (1 - alpha) + patch * alpha, 0, 255).astype(
        np.uint8
    )
    return result, "feathered_alpha"


def art_bbox(png_bytes: bytes) -> Image.Image:
    """The composed artwork cropped to the bounding box of its visible (alpha) pixels."""
    try:
        image = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    except (OSError, SyntaxError, ValueError):
        raise MockupError("invalid_artwork") from None
    box = image.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    if box is None:
        raise MockupError("artwork_empty")
    return image.crop(box)


def fit_into_box(art: Image.Image, rect: Rect) -> tuple[Image.Image, tuple[int, int]]:
    """Scale ``art`` to fit ``rect`` keeping its aspect; returns (image, top-left in photo)."""
    x, y, w, h = rect
    scale = min(w / art.width, h / art.height)
    size = (max(1, round(art.width * scale)), max(1, round(art.height * scale)))
    fitted = art.resize(size, Image.Resampling.LANCZOS)
    return fitted, (x + (w - size[0]) // 2, y + (h - size[1]) // 2)


def _hex_rgb(color: str | None, fallback: tuple[int, int, int]) -> np.ndarray:
    try:
        if color and len(color) == 7 and color[0] == "#":
            return np.array([int(color[i : i + 2], 16) for i in (1, 3, 5)], np.float32)
    except ValueError:
        pass
    return np.array(fallback, np.float32)


def _texture(base: np.ndarray) -> np.ndarray:
    """Local luminance relative to its neighbourhood (grain, weave, brushing), around 1."""
    lum = cv2.cvtColor(base, cv2.COLOR_RGB2GRAY).astype(np.float32)
    local = cv2.GaussianBlur(lum, (0, 0), 6)
    return np.clip(lum / np.maximum(local, 8.0), 0.55, 1.45)[..., None]


def _shift(plane: np.ndarray, dx: int, dy: int) -> np.ndarray:
    return np.roll(np.roll(plane, dy, axis=0), dx, axis=1)


def blend_design(
    base: np.ndarray,
    art: Image.Image,
    position: tuple[int, int],
    technique: str,
    color_hex: str | None,
) -> np.ndarray:
    """Draw ``art`` (RGBA) on ``base`` at ``position`` the way ``technique`` would show."""
    height, width = base.shape[:2]
    alpha = np.zeros((height, width), np.float32)
    rgb = np.zeros((height, width, 3), np.float32)
    ax, ay = position
    x0, y0 = max(ax, 0), max(ay, 0)
    x1, y1 = min(ax + art.width, width), min(ay + art.height, height)
    if x1 <= x0 or y1 <= y0:
        raise MockupError("artwork_outside_photo")
    pixels = np.asarray(art, dtype=np.float32)[y0 - ay : y1 - ay, x0 - ax : x1 - ax]
    alpha[y0:y1, x0:x1] = pixels[..., 3] / 255
    rgb[y0:y1, x0:x1] = pixels[..., :3]
    alpha = np.asarray(cv2.GaussianBlur(alpha, (0, 0), 0.7), dtype=np.float32)
    texture = _texture(base)
    plain = base.astype(np.float32)
    # Edge effects are 1-2 px wide whatever the photo size.
    step = 1 if max(width, height) < 900 else 2

    if technique in {"engraved", "embossed"}:
        fallback = tuple(int(v) for v in (plain.reshape(-1, 3).mean(axis=0) * 0.45))
        tone = _hex_rgb(color_hex, fallback)  # type: ignore[arg-type]
        material = np.clip(tone * (0.72 + 0.28 * texture), 0, 255)
        if technique == "engraved":
            # Burnt-in: the design tone keeps the material grain; a thin shadow on the lit edge.
            shadow = np.clip(_shift(alpha, step, step) - alpha, 0, 1)[..., None]
            lit = np.clip(alpha - _shift(alpha, step, step), 0, 1)[..., None]
            out = plain * (1 - 0.35 * shadow)
            cover = alpha[..., None] * 0.92
            out = out * (1 - cover) + material * cover
            out = np.clip(out * (1 + 0.12 * lit), 0, 255)
        else:
            # Raised: highlight on the upper-left edge, shadow on the lower-right.
            highlight = np.clip(alpha - _shift(alpha, step, step), 0, 1)[..., None]
            shadow = np.clip(_shift(alpha, step, step) - alpha, 0, 1)[..., None]
            cover = alpha[..., None] * 0.85
            out = plain * (1 - 0.4 * shadow)
            out = out * (1 - cover) + (0.5 * plain + 0.5 * material) * cover
            out = np.clip(out * (1 + 0.3 * highlight), 0, 255)
    elif technique == "embroidered":
        rng = np.random.default_rng(7)
        grain = cv2.GaussianBlur(rng.random((height, width)).astype(np.float32), (0, 0), 0.8)
        noise = ((grain - grain.mean()) / max(float(grain.std()), 1e-3))[..., None]
        thread = np.clip(rgb * (1 + 0.06 * noise) * (0.9 + 0.1 * texture), 0, 255)
        edge = np.clip(_shift(alpha, step, step) - alpha, 0, 1)[..., None]
        cover = alpha[..., None]
        out = plain * (1 - 0.3 * edge)
        out = out * (1 - cover) + thread * cover
    else:
        # Printed ink: normal over, slightly modulated by the material's own light.
        ink = np.clip(rgb * (0.9 + 0.1 * texture), 0, 255)
        cover = alpha[..., None] * 0.97
        out = plain * (1 - cover) + ink * cover
    return np.clip(out, 0, 255).astype(np.uint8)


INSET = 0.06  # share of the located box left free on each side


def _strip_white_backdrop(image: Image.Image) -> Image.Image:
    """Turn a flat light outer backdrop transparent so mockups don't paste a bright rectangle."""
    rgba = np.asarray(image.convert("RGBA")).copy()
    h, w = rgba.shape[:2]
    if h < 4 or w < 4:
        return image
    corners = np.array(
        [rgba[0, 0], rgba[0, w - 1], rgba[h - 1, 0], rgba[h - 1, h - 1 if h == w else w - 1]],
        dtype=np.int16,
    )
    if not ((corners[:, 3] >= 250).all() and (corners[:, :3].min(axis=1) >= 220).all()):
        return image
    corner_rgb = np.median(corners[:, :3], axis=0)
    if np.abs(corners[:, :3] - corner_rgb).max() > 18:
        return image
    rgb = rgba[..., :3].astype(np.int16)
    is_backdrop = (np.abs(rgb - corner_rgb).max(axis=2) <= 22) & (rgb.min(axis=2) >= 210)
    mask = np.zeros((h + 2, w + 2), np.uint8)
    work = is_backdrop.astype(np.uint8) * 255
    for sx, sy in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        if work[sy, sx] == 255:
            cv2.floodFill(work, mask, (sx, sy), 128)
    backdrop = work == 128
    if not backdrop.any():
        return image
    keep = (~backdrop).astype(np.float32)
    alpha = np.clip(cv2.GaussianBlur(keep, (0, 0), 0.7), 0, 1) * 255
    rgba[..., 3] = np.minimum(rgba[..., 3].astype(np.float32), alpha).astype(np.uint8)
    return Image.fromarray(rgba)


def render_mockup(
    clean_photo: np.ndarray,
    artwork_png: bytes,
    box: Rect,
    technique: str,
    color_hex: str | None,
) -> bytes:
    """One mockup JPEG: artwork fitted into ``box`` of the cleaned photo.

    The design is fitted a little inside the located box: a model's box is approximate,
    and a new design of another shape must not spill past the product's edge.
    """
    raw = Image.open(io.BytesIO(artwork_png)).convert("RGBA")
    stripped = _strip_white_backdrop(raw)
    out_buf = io.BytesIO()
    stripped.save(out_buf, "PNG")
    art = art_bbox(out_buf.getvalue())
    x, y, w, h = box
    pad_w, pad_h = round(w * INSET), round(h * INSET)
    fitted, position = fit_into_box(art, (x + pad_w, y + pad_h, w - 2 * pad_w, h - 2 * pad_h))
    image = blend_design(
        clean_photo, fitted, position, technique if technique in TECHNIQUES else "other", color_hex
    )
    return encode_jpeg(image)


# --- Layer-stack mockups ---------------------------------------------------------------
# Like the storefront mockups customers see: the product photo with the old design
# removed (base), the print area (mask, a shape warped onto the photo), the design placed
# in it, then the photo's own shading multiplied on top and its highlights screened on.
# Choosing an option only swaps the design; every other layer stays.

SHAPES = {"rectangle", "rounded_rectangle", "ellipse", "contour"}
# A print stops short of the product's rim, as on real items: the bare rim (bevel, edge)
# of the blank shows around the design and gives the product its thickness.
PRINT_INSET = 0.025
# Share of the face that differs clearly from the bare lit material: old print traces.
LEFTOVER_SHARE = 0.008
COVERAGES = {"full_face", "mark", "outline"}
# Supplier blank shapes -> print-area shape (anything else is traced from the photo).
BLANK_SHAPES = {
    "circle": "ellipse",
    "round": "ellipse",
    "oval": "ellipse",
    "ellipse": "ellipse",
    "rectangle": "rectangle",
    "square": "rectangle",
    "rounded_rectangle": "rounded_rectangle",
    "rounded": "rounded_rectangle",
}
LIGHT_OPACITY = 0.6
# Strength of the broad sheen on a cut-out face, by how glossy Gemini saw the item.
GLOSS_SHEEN = {"glossy": 0.12, "satin": 0.05, "matte": 0.0}

Quad = list[tuple[float, float]]  # top-left, top-right, bottom-right, bottom-left (px)


def quad_px(points: list[int] | None, rect: Rect, width: int, height: int) -> Quad:
    """Four corners in pixels from 8 ints on the 0-1000 scale; the box corners otherwise.

    Gemini's corners are used only when they form a convex quad inside the photo that
    roughly matches the located box (a wild answer falls back to the box).
    """
    x, y, w, h = rect
    box: Quad = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    if not points or len(points) != 8:
        return box
    quad = [(points[i] / 1000 * width, points[i + 1] / 1000 * height) for i in range(0, 8, 2)]
    if any(not (0 <= px <= width and 0 <= py <= height) for px, py in quad):
        return box
    contour = np.array(quad, np.float32)
    if not cv2.isContourConvex(contour.reshape(-1, 1, 2)):
        return box
    area = abs(cv2.contourArea(contour))
    if not 0.5 * w * h <= area <= 1.6 * w * h:
        return box
    return quad


def _design_size(quad: Quad) -> tuple[int, int]:
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = quad
    top, bottom = np.hypot(x1 - x0, y1 - y0), np.hypot(x2 - x3, y2 - y3)
    left, right = np.hypot(x3 - x0, y3 - y0), np.hypot(x2 - x1, y2 - y1)
    return max(2, round((top + bottom) / 2)), max(2, round((left + right) / 2))


def _homography(quad: Quad, size: tuple[int, int]) -> np.ndarray:
    w, h = size
    src = np.array([(0, 0), (w, 0), (w, h), (0, h)], np.float32)
    return cv2.getPerspectiveTransform(src, np.array(quad, np.float32))


def shape_mask(size: tuple[int, int], shape: str, corner_radius: float = 0.12) -> np.ndarray:
    """Print-area alpha (float 0-1) in design space, anti-aliased."""
    w, h = size
    scale = 4  # draw large, shrink: smooth edges
    big = np.zeros((h * scale, w * scale), np.uint8)
    if shape == "ellipse":
        cv2.ellipse(
            big,
            (w * scale // 2, h * scale // 2),
            (w * scale // 2, h * scale // 2),
            0,
            0,
            360,
            255,
            -1,
        )
    elif shape == "rounded_rectangle":
        r = max(1, round(min(w, h) * scale * min(max(corner_radius, 0.0), 0.5)))
        cv2.rectangle(big, (r, 0), (w * scale - r, h * scale), 255, -1)
        cv2.rectangle(big, (0, r), (w * scale, h * scale - r), 255, -1)
        for cx, cy in (
            (r, r),
            (w * scale - r, r),
            (r, h * scale - r),
            (w * scale - r, h * scale - r),
        ):
            cv2.circle(big, (cx, cy), r, 255, -1)
    else:
        big[:] = 255
    small = cv2.resize(big, (w, h), interpolation=cv2.INTER_AREA)
    return small.astype(np.float32) / 255


def _order_corners(points: np.ndarray) -> Quad:
    """Four points as top-left, top-right, bottom-right, bottom-left."""
    pts = np.asarray(points, np.float32).reshape(4, 2)
    total, diff = pts.sum(axis=1), np.diff(pts, axis=1).ravel()
    ordered = [
        pts[np.argmin(total)],
        pts[np.argmin(diff)],
        pts[np.argmax(total)],
        pts[np.argmax(diff)],
    ]
    return [(float(x), float(y)) for x, y in ordered]


def snap_print_area(
    base: np.ndarray, quad: Quad, shape: str
) -> tuple[Quad, np.ndarray | None, dict[str, Any]]:
    """Trace the real printable face around Gemini's quad and fit the shape to its edge.

    GrabCut separates the face from its surroundings inside a slightly larger box; the
    outline then gives an exact ellipse / rectangle (or the traced contour itself). A
    trace that disagrees strongly with Gemini's area is ignored (the quad stays).
    """
    height, width = base.shape[:2]
    xs, ys = [p[0] for p in quad], [p[1] for p in quad]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    pad_x, pad_y = (x1 - x0) * 0.04, (y1 - y0) * 0.04
    rx0, ry0 = max(0, int(x0 - pad_x)), max(0, int(y0 - pad_y))
    rx1, ry1 = min(width, int(x1 + pad_x) + 1), min(height, int(y1 + pad_y) + 1)
    if rx1 - rx0 < 16 or ry1 - ry0 < 16:
        return quad, None, {"snap": "too_small"}
    scale = min(1.0, 600 / max(width, height))
    small = cv2.resize(base, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    sh, sw = small.shape[:2]
    gc = np.full((sh, sw), cv2.GC_BGD, np.uint8)
    gc[int(ry0 * scale) : int(ry1 * scale), int(rx0 * scale) : int(rx1 * scale)] = cv2.GC_PR_FGD
    # GrabCut needs background samples even when the face fills the photo.
    edge = max(2, round(min(sh, sw) * 0.01))
    for ring in (gc[:edge], gc[-edge:], gc[:, :edge], gc[:, -edge:]):
        ring[ring == cv2.GC_PR_FGD] = cv2.GC_PR_BGD
    if not (gc == cv2.GC_BGD).any():
        gc[:edge] = cv2.GC_BGD
        gc[-edge:] = cv2.GC_BGD
    # The middle of Gemini's area is surely the face.
    cx, cy = (x0 + x1) / 2 * scale, (y0 + y1) / 2 * scale
    cv2.ellipse(
        gc,
        (round(cx), round(cy)),
        (max(1, round((x1 - x0) * scale * 0.25)), max(1, round((y1 - y0) * scale * 0.25))),
        0,
        0,
        360,
        cv2.GC_FGD,
        -1,
    )
    try:
        bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
        cv2.grabCut(
            cv2.cvtColor(small, cv2.COLOR_RGB2BGR),
            gc,
            (0, 0, 0, 0),
            bgd,
            fgd,
            4,
            cv2.GC_INIT_WITH_MASK,
        )
    except cv2.error:
        return quad, None, {"snap": "grabcut_failed"}
    face: Any = np.isin(gc, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.uint8)
    face = cv2.morphologyEx(face, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(face, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return quad, None, {"snap": "no_contour"}
    contour = max(contours, key=cv2.contourArea).astype(np.float32) / scale
    area = float(cv2.contourArea(contour))
    expected = abs(float(cv2.contourArea(np.array(quad, np.float32))))
    if shape == "ellipse":
        expected *= np.pi / 4
    ratio = area / max(expected, 1.0)
    if not 0.65 <= ratio <= 1.35 or len(contour) < 5:
        return quad, None, {"snap": "rejected", "area_ratio": round(ratio, 3)}
    info: dict[str, Any] = {"snap": "fitted", "area_ratio": round(ratio, 3)}
    if shape == "ellipse":
        (cx, cy), (ew, eh), angle = cv2.fitEllipse(contour)
        # Keep the design upright: a near-circle's fitted angle means nothing, and a tilted
        # oval is still printed upright on the product; use the ellipse's upright extent.
        rad = np.deg2rad(angle)
        half_w = np.hypot(ew / 2 * np.cos(rad), eh / 2 * np.sin(rad))
        half_h = np.hypot(ew / 2 * np.sin(rad), eh / 2 * np.cos(rad))
        upright: Quad = [
            (cx - half_w, cy - half_h),
            (cx + half_w, cy - half_h),
            (cx + half_w, cy + half_h),
            (cx - half_w, cy + half_h),
        ]
        return upright, None, info
    if shape in {"rectangle", "rounded_rectangle"}:
        approx = cv2.approxPolyDP(contour, 0.02 * cv2.arcLength(contour, True), True)
        if len(approx) == 4 and cv2.isContourConvex(approx):
            return _order_corners(approx), None, info | {"fit": "polygon"}
        return _order_corners(cv2.boxPoints(cv2.minAreaRect(contour))), None, info
    # Irregular faces (hearts, stars ...): the traced outline is the mask.
    mask = np.zeros((height, width), np.uint8)
    cv2.drawContours(mask, [np.round(contour).astype(np.int32)], -1, 255, -1)
    soft = cv2.GaussianBlur(mask.astype(np.float32) / 255, (0, 0), 1.0)
    return _order_corners(cv2.boxPoints(cv2.minAreaRect(contour))), soft, info | {"fit": "contour"}


def build_template(
    base: np.ndarray,
    quad: Quad,
    shape: str,
    corner_radius: float,
    coverage: str,
    technique: str,
    color_hex: str | None,
    mask_override: np.ndarray | None = None,
    *,
    inset: float = 0.0,
    hardware: list[Rect] | None = None,
    rebuild: bool | None = None,
    edge_hex: str | None = None,
    gloss: str = "satin",
) -> dict[str, Any]:
    """The mockup's fixed layers (arrays) and its JSON description.

    ``quad`` (or ``mask_override``) is the whole printable face. The design goes ``inset``
    inside it; ``hardware`` boxes (hanger, hole, string) become a TOP layer kept over the
    design; ``rebuild`` repaints the face as plain material (True), never (False) or when
    traces of an old print remain (None).
    """
    height, width = base.shape[:2]
    shape = shape if shape in SHAPES else "rectangle"
    if coverage == "outline":
        template = _outline_template(base, quad, shape, technique, color_hex, hardware or [])
        template["spec"]["edge_hex"] = edge_hex
        template["spec"]["gloss"] = gloss if gloss in GLOSS_SHEEN else "satin"
        return template
    face_size = _design_size(quad)
    face: Any
    if mask_override is not None:
        face = mask_override.astype(np.float32)
    else:
        face = cv2.warpPerspective(
            shape_mask(face_size, "rectangle" if shape == "contour" else shape, corner_radius),
            _homography(quad, face_size),
            (width, height),
            flags=cv2.INTER_LINEAR,
        )
    if not (face > 0.5).any():
        raise MockupError("print_area_empty")
    quad = _shrink(quad, inset)
    size = _design_size(quad)
    matrix = _homography(quad, size)
    mask: Any
    if mask_override is not None:
        reach = max(1, round(min(face_size) * inset)) * 2 + 1
        mask = cv2.erode(face, np.ones((reach, reach), np.uint8)) if inset > 0 else face
    else:
        mask = cv2.warpPerspective(
            shape_mask(size, "rectangle" if shape == "contour" else shape, corner_radius),
            matrix,
            (width, height),
            flags=cv2.INTER_LINEAR,
        )
    lum = cv2.cvtColor(base, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    inside = mask > 0.5
    if not inside.any():
        raise MockupError("print_area_empty")
    on_face = face > 0.5
    # Only the surface's LIGHTING is carried over, never its details: the cleaned photo
    # may still hold traces of the old design, which must not ghost onto ours. The
    # lighting is the print area's luminance blurred within the mask (no bleed from
    # outside), relative to its bright common tone.
    sigma = max(3.0, min(face_size) * 0.05)
    # Upper envelope first: a grey-scale dilation swallows dark leftovers (old motifs,
    # letters) so only the broad light falloff of the surface remains.
    reach = max(3, round(min(face_size) * 0.12)) | 1
    envelope = cv2.dilate(lum, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (reach, reach)))
    weight = cv2.GaussianBlur(face, (0, 0), sigma)
    lighting = cv2.GaussianBlur(envelope * face, (0, 0), sigma) / np.maximum(weight, 1e-3)
    reference = max(float(np.percentile(lighting[on_face], 90)), 0.05)
    shade = np.clip(lighting / reference, 0.45, 1.0)
    # Highlights: only spots clearly brighter than the lit surface (gloss, reflections).
    # Gloss is small and much brighter than the surface around it.
    light = np.clip((lum - lighting - 0.02) * 6.0, 0, 1)
    light = cv2.GaussianBlur(light, (0, 0), 1.0)
    # The bare material's colour: face pixels that follow the surface's lighting.
    plain = on_face & (np.abs(lum - lighting) < 0.05)
    if int(plain.sum()) <= 50:
        plain = on_face
    # Colour at full light: each plain pixel divided by how lit it is.
    tone = np.median(base[plain].astype(np.float32) / 255 / shade[plain][:, None], axis=0)
    tone = np.clip(tone, 0, 1)
    surface = np.clip(tone[None, None, :] * shade[..., None], 0, 1)
    surface = 1 - (1 - surface) * (1 - light[..., None] * LIGHT_OPACITY)
    top = _hardware_mask(base, hardware or [], face, surface)
    lab = cv2.cvtColor(base, cv2.COLOR_RGB2LAB).astype(np.float32)
    lab_surface = cv2.cvtColor((surface * 255).astype(np.uint8), cv2.COLOR_RGB2LAB).astype(
        np.float32
    )
    delta = np.linalg.norm(lab - lab_surface, axis=2)
    core = cv2.erode(on_face.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    core &= top < 0.5
    leftover = float((delta[core] > 18).mean()) if core.any() else 0.0
    # Natural texture and gloss stay under the threshold; a leftover motif does not.
    rebuilt = bool(rebuild) if rebuild is not None else leftover > LEFTOVER_SHARE
    if rebuilt:
        # Old print traces are painted over with the bare, lit material; the face's own
        # silhouette and the hardware stay from the photo.
        fill = cv2.GaussianBlur(cv2.erode(face, np.ones((3, 3), np.uint8)), (0, 0), 1.0) * (1 - top)
        base = (base * (1 - fill[..., None]) + surface * 255 * fill[..., None]).astype(np.uint8)
    lum_tone = float(tone @ np.array([0.299, 0.587, 0.114]))
    substrate = "white" if lum_tone > 0.72 and float(tone.max() - tone.min()) < 0.12 else "colored"
    return {
        "base": base,
        "mask": mask,
        "shade": shade,
        "light": light,
        "top": top,
        "spec": {
            "schema_version": "mockup-template.v1",
            "width": width,
            "height": height,
            "quad": [[round(x, 2), round(y, 2)] for x, y in quad],
            "design_size": list(size),
            "shape": shape,
            "corner_radius": corner_radius,
            "coverage": coverage if coverage in COVERAGES else "full_face",
            "technique": technique if technique in TECHNIQUES else "other",
            "color_hex": color_hex,
            "substrate": substrate,
            "surface_rebuilt": rebuilt,
            "leftover_share": round(leftover, 4),
            "inset": inset,
            "layers": [
                {"name": "base", "file": "base.jpg"},
                {
                    "name": "design",
                    "slot": True,
                    "mask": "mask.png",
                    # Ink on a white blank: white means no ink, the material shows through.
                    "blend": "multiply" if substrate == "white" else "normal",
                },
                {"name": "shade", "file": "shade.png", "blend": "multiply", "opacity": 1.0},
                {"name": "light", "file": "light.png", "blend": "screen", "opacity": LIGHT_OPACITY},
                {"name": "top", "file": "top.png", "blend": "normal", "opacity": 1.0},
            ],
        },
    }


def _outline_template(
    base: np.ndarray,
    quad: Quad,
    shape: str,
    technique: str,
    color_hex: str | None,
    hardware: list[Rect],
) -> dict[str, Any]:
    """A cut-out product (acrylic, wood shape): the photo with the object removed.

    Nothing is repainted: the design brings its own silhouette. The hanger left in the
    photo (string, hook) becomes the TOP layer, and its lowest point is where the
    design's hanging hole goes.
    """
    height, width = base.shape[:2]
    size = _design_size(quad)
    top = _string_mask(base, hardware)
    hanger = hanger_point(top, hardware)
    zeros = np.zeros((height, width), np.float32)
    return {
        "base": base,
        "mask": zeros,
        "shade": np.ones((height, width), np.float32),
        "light": zeros,
        "top": top,
        "spec": {
            "schema_version": "mockup-template.v1",
            "width": width,
            "height": height,
            "quad": [[round(x, 2), round(y, 2)] for x, y in quad],
            "design_size": list(size),
            "shape": shape,
            "corner_radius": 0.0,
            "coverage": "outline",
            "technique": technique if technique in TECHNIQUES else "other",
            "color_hex": color_hex,
            "substrate": "cutout",
            "surface_rebuilt": False,
            "leftover_share": 0.0,
            "inset": 0.0,
            "hanger": [round(hanger[0], 1), round(hanger[1], 1)] if hanger else None,
            "layers": [
                {"name": "base", "file": "base.jpg"},
                {"name": "design", "slot": True, "blend": "normal"},
                {"name": "top", "file": "top.png", "blend": "normal", "opacity": 1.0},
            ],
        },
    }


def _string_mask(base: np.ndarray, boxes: list[Rect]) -> np.ndarray:
    """Thin hanger pixels (string, ribbon, hook) inside the judged boxes, 0-1.

    A hanger is sharp and thin against its surroundings: it differs from a median blur
    of the photo that is wider than the string. The largest piece per box is kept.
    """
    height, width = base.shape[:2]
    top = np.zeros((height, width), np.float32)
    if not boxes:
        return top
    k = max(5, round(min(height, width) * 0.03)) | 1
    lab = cv2.cvtColor(base, cv2.COLOR_RGB2LAB).astype(np.float32)
    smooth = cv2.cvtColor(cv2.medianBlur(base, min(k, 255)), cv2.COLOR_RGB2LAB).astype(np.float32)
    differs = (np.linalg.norm(lab - smooth, axis=2) > 18).astype(np.uint8)
    for x, y, w, h in boxes:
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(width, x + w), min(height, y + h)
        if x1 <= x0 or y1 <= y0:
            continue
        piece = cv2.morphologyEx(differs[y0:y1, x0:x1], cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        n, labels, stats, _ = cv2.connectedComponentsWithStats(piece)
        if n <= 1:
            continue
        keep = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        found = labels == keep
        # Remnants beside the hanger (an old ring, a reflection) differ from its material:
        # keep the pixels coloured like the hanger's upper half, where it is clearest.
        rows = np.nonzero(found.any(axis=1))[0]
        upper = found.copy()
        upper[rows[0] + (rows[-1] - rows[0]) // 2 + 1 :] = False
        box_lab = lab[y0:y1, x0:x1]
        colour = np.median(box_lab[upper], axis=0)
        alike = (np.linalg.norm(box_lab - colour, axis=2) < 28) & found
        alike = cv2.morphologyEx(alike.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        n, labels, stats, _ = cv2.connectedComponentsWithStats(alike)
        if n > 1:
            found = labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        top[y0:y1, x0:x1] = np.maximum(top[y0:y1, x0:x1], found.astype(np.float32))
    out: np.ndarray = np.clip(cv2.GaussianBlur(top, (0, 0), 0.8), 0, 1)
    return out


def hanger_point(top: np.ndarray, boxes: list[Rect]) -> tuple[float, float] | None:
    """Where the hanger ends (its lowest pixels): the design's hole hangs there.

    Falls back to the bottom centre of the lowest judged box when no pixels were traced.
    """
    ys, xs = np.nonzero(top > 0.5)
    if len(ys):
        bottom = ys.max()
        near = ys >= bottom - max(2, round(top.shape[0] * 0.004))
        return float(np.median(xs[near])), float(bottom)
    if not boxes:
        return None
    x, y, w, h = max(boxes, key=lambda b: b[1] + b[3])
    return x + w / 2, float(y + h)


def art_hole(alpha: np.ndarray) -> tuple[float, float] | None:
    """Centre of the design's hanging hole: a small transparent island near its top."""
    solid = (alpha > 127).astype(np.uint8)
    ys, _xs = np.nonzero(solid)
    if not len(ys):
        return None
    top_y, bottom_y = ys.min(), ys.max()
    holes = 1 - solid
    n, labels, stats, centroids = cv2.connectedComponentsWithStats(holes)
    height, width = alpha.shape
    best = None
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if x == 0 or y == 0 or x + w >= width or y + h >= height:
            continue  # touches the border: outside the shape, not a hole
        if area < 4 or area > solid.sum() * 0.05:
            continue
        cy = centroids[i][1]
        if cy > top_y + (bottom_y - top_y) * 0.3:
            continue
        if best is None or cy < best[1]:
            best = (float(centroids[i][0]), float(cy))
    return best


def _render_outline(
    base: np.ndarray,
    top: np.ndarray | None,
    spec: dict[str, Any],
    design: np.ndarray,
    matrix: np.ndarray,
) -> bytes:
    """A cut-out product hung in the photo: hole on the hanger, acrylic edge and gloss."""
    height, width = base.shape[:2]
    hanger = spec.get("hanger")
    hole = art_hole(design[..., 3])
    if hanger and hole:
        point = matrix @ np.array([hole[0], hole[1], 1.0])
        dx, dy = hanger[0] - point[0] / point[2], hanger[1] - point[1] / point[2]
        matrix = np.array([[1, 0, dx], [0, 1, dy], [0, 0, 1]], np.float64) @ matrix
    warped = cv2.warpPerspective(
        design, matrix, (width, height), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0, 0)
    )
    alpha = warped[..., 3] / 255
    if float(alpha.max(initial=0)) <= 0:
        raise MockupError("artwork_outside_photo")
    ys, xs = np.nonzero(alpha > 0.5)
    span = max(int(xs.max() - xs.min()), int(ys.max() - ys.min()), 2)
    photo = base.astype(np.float32) / 255
    # A soft shadow on what is behind (the hanging piece stands off it).
    offset = max(2, round(span * 0.015))
    shadow = cv2.GaussianBlur(_shift(alpha, offset // 2, offset), (0, 0), offset * 1.5)
    out = photo * (1 - 0.3 * shadow[..., None])
    # The item's thickness: its cut side shows below-right of the face, in the edge colour
    # Gemini saw on the product photo (pale for clear acrylic, grain colour for wood).
    thick = max(1, round(span * 0.006))
    side = np.clip(_shift(alpha, thick, thick) - alpha, 0, 1)[..., None]
    edge = _hex_rgb(spec.get("edge_hex"), (235, 235, 235)).astype(np.float32) / 255
    out = out * (1 - side) + (out * 0.3 + edge * 0.7) * side
    a = alpha[..., None]
    out = out * (1 - a) + (warped[..., :3] / 255) * a
    # A broad diagonal sheen across the face, as strong as the item is glossy.
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    u = ((xx - xs.min()) + (yy - ys.min())) / (2 * span)
    strength = GLOSS_SHEEN.get(str(spec.get("gloss") or "satin"), GLOSS_SHEEN["satin"])
    sheen = np.exp(-(((u - 0.3) / 0.1) ** 2)) * strength * alpha
    out = 1 - (1 - out) * (1 - sheen[..., None])
    if top is not None:
        t = top[..., None]
        out = out * (1 - t) + photo * t  # the hanger stays in front
    return encode_jpeg(np.clip(out * 255, 0, 255).astype(np.uint8))


def _shrink(quad: Quad, inset: float) -> Quad:
    """The quad moved ``inset`` of its size toward its centre."""
    if inset <= 0:
        return quad
    cx = sum(x for x, _ in quad) / 4
    cy = sum(y for _, y in quad) / 4
    k = 1 - 2 * inset
    return [(cx + (x - cx) * k, cy + (y - cy) * k) for x, y in quad]


def _hardware_mask(
    base: np.ndarray, boxes: list[Rect], face: np.ndarray, surface: np.ndarray
) -> np.ndarray:
    """Hanger, hole and string pixels over the face: they stay on top of the design."""
    height, width = base.shape[:2]
    top = np.zeros((height, width), np.float32)
    if not boxes:
        return top
    lab = cv2.cvtColor(base, cv2.COLOR_RGB2LAB).astype(np.float32)
    lab_surface = cv2.cvtColor((surface * 255).astype(np.uint8), cv2.COLOR_RGB2LAB).astype(
        np.float32
    )
    differs = np.linalg.norm(lab - lab_surface, axis=2) > 20
    near = cv2.dilate((face > 0.5).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    hard: Any = np.zeros((height, width), np.uint8)
    for x, y, w, h in boxes:
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(width, x + w), min(height, y + h)
        if x1 > x0 and y1 > y0:
            hard[y0:y1, x0:x1] = (differs & near)[y0:y1, x0:x1]
    hard = cv2.morphologyEx(hard, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    # Hardware comes from outside the face (a string, a hook) and what it passes through
    # (the hole): keep only pieces linked to the outside, never an isolated motif.
    outside = (face <= 0.5).astype(np.uint8)
    n, labels = cv2.connectedComponents(hard)
    linked = np.zeros(n, bool)
    linked[np.unique(labels[(cv2.dilate(outside, np.ones((3, 3), np.uint8)) > 0) & (hard > 0)])] = (
        True
    )
    linked[0] = False
    for _ in range(4):  # the hole touches the string, a hook touches the hole ...
        grown = cv2.dilate(
            np.isin(labels, np.nonzero(linked)[0]).astype(np.uint8), np.ones((5, 5), np.uint8)
        )
        touched = np.unique(labels[(grown > 0) & (hard > 0)])
        if linked[touched].all():
            break
        linked[touched] = True
        linked[0] = False
    hard = np.isin(labels, np.nonzero(linked)[0]).astype(np.uint8)
    hard = cv2.dilate(hard, np.ones((3, 3), np.uint8))
    out: np.ndarray = np.clip(cv2.GaussianBlur(hard.astype(np.float32), (0, 0), 0.8), 0, 1)
    return out


def template_files(base: np.ndarray, template: dict[str, Any]) -> dict[str, bytes]:
    """The template as files: shade and light carry the print-area mask as alpha."""
    alpha = np.clip(template["mask"] * 255, 0, 255).astype(np.uint8)

    def grey(values: np.ndarray) -> bytes:
        plane = np.clip(values * 255, 0, 255).astype(np.uint8)
        return encode_png(np.dstack([plane, plane, plane, alpha]))

    import json

    base = template.get("base", base)
    top = np.clip(template.get("top", np.zeros(base.shape[:2])) * 255, 0, 255).astype(np.uint8)
    return {
        "base.jpg": encode_jpeg(base, max_side=max(base.shape[:2]), quality=92),
        "top.png": encode_png(np.dstack([base, top])),
        "mask.png": encode_png(alpha),
        "shade.png": grey(template["shade"]),
        "light.png": grey(template["light"]),
        "template.json": json.dumps(template["spec"], sort_keys=True, indent=2).encode(),
    }


def _fit_design(art: Image.Image, size: tuple[int, int], coverage: str) -> Image.Image:
    """The design at the print area's size: cover the whole face, or a mark kept whole."""
    w, h = size
    if coverage == "outline":
        # The design IS the object: its own silhouette, kept whole and centred.
        try:
            shape = art_bbox(_png_bytes(_strip_white_backdrop(art)))
        except MockupError:
            shape = art_bbox(_png_bytes(art))
        fitted, (x, y) = fit_into_box(shape, (0, 0, w, h))
        canvas = Image.new("RGBA", size)
        canvas.alpha_composite(fitted, (x, y))
        return canvas
    if coverage == "mark":
        try:
            mark = art_bbox(_png_bytes(_strip_white_backdrop(art)))
        except MockupError:  # the backdrop was the whole design
            mark = art_bbox(_png_bytes(art))
        pad = round(min(w, h) * INSET)
        fitted, (x, y) = fit_into_box(mark, (pad, pad, w - 2 * pad, h - 2 * pad))
        canvas = Image.new("RGBA", size)
        canvas.alpha_composite(fitted, (x, y))
        return canvas
    return ImageOps.fit(art, size, method=Image.Resampling.LANCZOS)


def _png_bytes(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def render_stack(base: np.ndarray, template: dict[str, Any], artwork_png: bytes) -> bytes:
    """One mockup JPEG: the design warped into the print area, then shade and light."""
    spec = template["spec"]
    base = template.get("base", base)
    top = template.get("top")
    quad = [tuple(point) for point in spec["quad"]]
    size = (int(spec["design_size"][0]), int(spec["design_size"][1]))
    try:
        art = Image.open(io.BytesIO(artwork_png)).convert("RGBA")
    except (OSError, SyntaxError, ValueError):
        raise MockupError("invalid_artwork") from None
    white = spec.get("substrate") == "white"
    if spec["coverage"] == "full_face" and not white:
        # On a coloured blank the design's white backdrop is not printed.
        try:
            art = _strip_white_backdrop(art)
        except MockupError:
            pass
    design = np.asarray(_fit_design(art, size, spec["coverage"]), np.float32)
    height, width = base.shape[:2]
    matrix = _homography(quad, size)
    if spec["coverage"] == "outline":
        return _render_outline(base, top, spec, design, matrix)
    warped = cv2.warpPerspective(
        design, matrix, (width, height), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0, 0)
    )
    alpha = (warped[..., 3] / 255) * template["mask"]
    if float(alpha.max(initial=0)) <= 0:
        raise MockupError("artwork_outside_photo")
    technique = spec["technique"]
    if technique != "printed" and technique != "other":
        rgba = np.dstack([warped[..., :3], alpha * 255]).astype(np.uint8)
        return encode_jpeg(
            blend_design(base, Image.fromarray(rgba), (0, 0), technique, spec["color_hex"])
        )
    a = alpha[..., None]
    out = base.astype(np.float32) / 255
    if white:
        # Ink on a white blank multiplies the material: the design's white is the bare
        # surface with its own texture, shading and gloss; colours sit in it like a print.
        ink = (warped[..., :3] / 255) * a + (1 - a)
        out = out * ink
        light = (template["light"] * LIGHT_OPACITY * 0.5)[..., None] * a
    else:
        out = out * (1 - a) + (warped[..., :3] / 255) * a
        # The photo's own shading on the design, then its highlights.
        out = out * (1 - a + a * template["shade"][..., None])
        light = (template["light"] * LIGHT_OPACITY)[..., None] * a
    out = 1 - (1 - out) * (1 - light)
    if top is not None:
        # Hanger, hole and string stay over the print.
        t = top[..., None]
        out = out * (1 - t) + (base.astype(np.float32) / 255) * t
    return encode_jpeg(np.clip(out * 255, 0, 255).astype(np.uint8))


def load_template(files: dict[str, bytes]) -> tuple[np.ndarray, dict[str, Any]]:
    """The stored template files back as arrays, for rendering a mockup on demand."""
    import json

    def grey(name: str) -> np.ndarray:
        with Image.open(io.BytesIO(files[name])) as image:
            return np.asarray(image.convert("L"), np.float32) / 255

    try:
        spec = json.loads(files["template.json"])
        base = np.asarray(Image.open(io.BytesIO(files["base.jpg"])).convert("RGB"), np.uint8)
        template = {
            "mask": grey("mask.png"),
            "shade": grey("shade.png"),
            "light": grey("light.png"),
            "spec": spec,
        }
        if "top.png" in files:
            with Image.open(io.BytesIO(files["top.png"])) as image:
                template["top"] = np.asarray(image.convert("RGBA"), np.float32)[..., 3] / 255
    except (KeyError, OSError, ValueError):
        raise MockupError("template_invalid") from None
    return base, template
