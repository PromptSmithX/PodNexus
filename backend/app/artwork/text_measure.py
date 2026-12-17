"""Measure the lettering Muse drew into the art, so live text replaces it exactly.

The main art is first drawn with sample text lettered in (a designer's mock-up), then the
same image is edited with the lettering removed. The pixels that differ between the two
are the lettering. Code measures it: where each text sits, its tilt and arc, its letter
height, fill colour and outline. Gemini only says which lettering belongs to which text
layer and which of our fonts is closest; geometry and colour are measured, never guessed.
"""

import io
import math
from typing import Any

import cv2
import numpy as np
from PIL import Image

# Lab distance above which a pixel changed between the lettered and erased images.
DIFF_THRESHOLD = 22.0
# Changes outside every lettering box above this share of the image: the edit redrew the
# art instead of only removing text, so the measurement is not trusted.
MAX_STRAY = 0.15
# A measured arc below this bend is level text.
MIN_CURVE = 0.08


def load_rgb(data: bytes, size: tuple[int, int] | None = None) -> np.ndarray:
    """RGB array (on white where transparent), optionally resized to ``size`` (w, h)."""
    image = Image.open(io.BytesIO(data)).convert("RGBA")
    flat = Image.new("RGB", image.size, (255, 255, 255))
    flat.paste(image, mask=image.getchannel("A"))
    if size is not None and flat.size != size:
        flat = flat.resize(size, Image.Resampling.LANCZOS)
    return np.asarray(flat)


def text_mask(lettered: np.ndarray, erased: np.ndarray) -> np.ndarray:
    """Pixels that changed between the lettered and the erased image (bool)."""
    a = cv2.cvtColor(lettered, cv2.COLOR_RGB2LAB).astype(np.float32)
    b = cv2.cvtColor(erased, cv2.COLOR_RGB2LAB).astype(np.float32)
    # Lab from 8-bit OpenCV: L is scaled to 0-255; bring it back to 0-100.
    a[..., 0] *= 100 / 255
    b[..., 0] *= 100 / 255
    changed = (np.linalg.norm(a - b, axis=2) > DIFF_THRESHOLD).astype(np.uint8)
    changed = cv2.morphologyEx(changed, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    changed = cv2.morphologyEx(changed, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    return changed > 0


def merge_changed(original_png: bytes, edited_png: bytes, grow: int = 6) -> bytes:
    """The original at full resolution with only the region the edit changed taken from it.

    An edit may come back smaller or slightly re-rendered; outside the changed region the
    original drawing is kept pixel for pixel.
    """
    return merge_erased(original_png, edited_png, grow)


def merge_erased(lettered_png: bytes, erased_png: bytes, grow: int = 6) -> bytes:
    """The lettered art at full resolution with only its lettering replaced by the edit.

    An edit may come back smaller or slightly re-rendered; outside the lettering the
    original drawing is kept pixel for pixel.
    """
    lettered_image = Image.open(io.BytesIO(lettered_png)).convert("RGBA")
    erased_image = Image.open(io.BytesIO(erased_png)).convert("RGBA")
    if erased_image.size != lettered_image.size:
        erased_image = erased_image.resize(lettered_image.size, Image.Resampling.LANCZOS)
    mask = text_mask(load_rgb(lettered_png), load_rgb(erased_png, size=lettered_image.size))
    soft = cv2.dilate(mask.astype(np.uint8) * 255, np.ones((2 * grow + 1, 2 * grow + 1), np.uint8))
    soft = cv2.GaussianBlur(soft, (0, 0), grow / 2)
    merged = Image.composite(erased_image, lettered_image, Image.fromarray(soft))
    buffer = io.BytesIO()
    merged.save(buffer, "PNG")
    return buffer.getvalue()


def stray_share(mask: np.ndarray, boxes: list[tuple[int, int, int, int]]) -> float:
    """Share of the image that changed outside the lettering boxes (x0, y0, x1, y1)."""
    outside = mask.copy()
    for x0, y0, x1, y1 in boxes:
        outside[max(0, y0) : max(0, y1), max(0, x0) : max(0, x1)] = False
    return float(outside.mean())


def _hex(rgb: np.ndarray) -> str:
    r, g, b = (int(round(float(v))) for v in rgb)
    return f"#{r:02x}{g:02x}{b:02x}"


def _contrast(a: np.ndarray, b: np.ndarray) -> float:
    """WCAG contrast ratio of two RGB colours (0-255)."""

    def luminance(rgb: np.ndarray) -> float:
        c = np.asarray(rgb, dtype=np.float64) / 255
        c = np.where(c <= 0.03928, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
        return float(0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2])

    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _theil_sen(xs: np.ndarray, ys: np.ndarray) -> float:
    """Median of pairwise slopes: a line fit that ignores a few odd points."""
    slopes = [
        (ys[j] - ys[i]) / (xs[j] - xs[i])
        for i in range(len(xs))
        for j in range(i + 1, len(xs))
        if abs(xs[j] - xs[i]) > 1e-6
    ]
    return float(np.median(slopes)) if slopes else 0.0


def _separate_letters(
    mask: np.ndarray, labels: np.ndarray, letters: list[int], tallest: float
) -> tuple[np.ndarray, list[int]]:
    """Letters as separate pieces: an outline often joins them, so peel it off until they
    come apart (bounded), keeping pieces of letter size."""
    if len(letters) >= 3:
        return labels, letters
    radius = 2
    while radius <= max(2, round(0.15 * tallest)):
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))
        core = cv2.erode(mask.astype(np.uint8), kernel)
        count, core_labels, stats, _ = cv2.connectedComponentsWithStats(core)
        if count > 1:
            top = float(stats[1:, cv2.CC_STAT_HEIGHT].max())
            pieces = [i for i in range(1, count) if stats[i, cv2.CC_STAT_HEIGHT] >= 0.35 * top]
            if len(pieces) >= 3:
                return core_labels, pieces
        radius += 2
    return labels, letters


def _letter_line_direction(labels: np.ndarray, letters: list[int]) -> np.ndarray | None:
    """Text direction from the letters' feet and heads (median slopes, so a tall capital
    or a descender such as "y" does not tilt it)."""
    if len(letters) < 3:
        return None
    feet, heads = [], []
    for index in letters:
        ys, xs = np.nonzero(labels == index)
        low, high = ys.argmax(), ys.argmin()
        feet.append((xs[low], ys[low]))
        heads.append((xs[high], ys[high]))
    f, h = np.array(feet, dtype=np.float64), np.array(heads, dtype=np.float64)
    if np.ptp(f[:, 0]) <= 0:
        return None
    slope = (_theil_sen(f[:, 0], f[:, 1]) + _theil_sen(h[:, 0], h[:, 1])) / 2
    if abs(slope) > math.tan(math.radians(45)):
        return None
    return np.array([1.0, slope]) / math.hypot(1.0, slope)


def _thinnest_direction(points: np.ndarray, limit: float = 40.0) -> np.ndarray:
    """Unit direction (within +-limit degrees of level) across which the points are thinnest."""
    centred = points - points.mean(axis=0)

    def thickness(degrees: float) -> float:
        a = math.radians(degrees)
        v = -math.sin(a) * centred[:, 0] + math.cos(a) * centred[:, 1]
        return float(np.percentile(v, 98) - np.percentile(v, 2))

    coarse = min(np.arange(-limit, limit + 0.1, 1.0), key=thickness)
    fine = min(np.arange(coarse - 1.0, coarse + 1.01, 0.1), key=thickness)
    a = math.radians(float(fine))
    return np.array([math.cos(a), math.sin(a)])


# A bend smaller than this share of the letter height is drawing wobble: straight text.
MIN_BEND = 0.06


MAX_END_CHANGE = (0.75, 1.3)
# A slice whose edge sits this far (share of the band) from the fitted edge is an outlier.
EDGE_OUTLIER = 0.12


def _robust_quadratic(x: np.ndarray, y: np.ndarray, band: float) -> np.ndarray | None:
    """Quadratic fit (bend, slope, offset) that drops slices far off the edge, one by one."""
    keep = np.ones(len(x), dtype=bool)
    while keep.sum() >= 5:
        fit = np.polyfit(x[keep], y[keep], 2)
        error = np.abs(np.polyval(fit, x) - y) / band
        error[~keep] = 0
        worst = int(np.argmax(error))
        if error[worst] <= EDGE_OUTLIER:
            return fit
        keep[worst] = False
    return None


def _limit_end_heights(warp: dict[str, list[float]]) -> None:
    """Pull the edges' bends together so each end's height stays in MAX_END_CHANGE."""
    shared = (warp["top"][1] + warp["bottom"][1]) / 2
    for u in (-1.0, 1.0):
        end = 1 + (warp["bottom"][0] - warp["top"][0]) * u + warp["bottom"][1] - warp["top"][1]
        low, high = MAX_END_CHANGE
        if low <= end <= high:
            continue
        # Height at the end = 1 + slopes*u + (bottom bend - top bend): fix the bends' gap.
        slopes = (warp["bottom"][0] - warp["top"][0]) * u
        gap = min(max(end, low), high) - 1 - slopes
        warp["top"][1] = round(shared - gap / 2, 3)
        warp["bottom"][1] = round(shared + gap / 2, 3)


def envelope(
    u: np.ndarray, v: np.ndarray, slices: int = 14
) -> tuple[dict[str, list[float]] | None, float, float]:
    """The shape the lettering is bent into, from its pixels in its own frame (u along
    the line, v across it, y down): top and bottom edges fitted as slope*x + bend*x**2
    over x in [-1, 1], in units of the letters' band height. Also the band height and
    the tilt correction (degrees counter-clockwise): a slope both edges share is the line
    being turned, not bent.
    """
    lo, hi = float(u.min()), float(u.max())
    half = max((hi - lo) / 2, 1.0)
    edges = np.linspace(lo, hi, slices + 1)
    xs, tops, bottoms = [], [], []
    counts: list[int] = []
    for a, b in zip(edges[:-1], edges[1:], strict=True):
        inside = (u >= a) & (u < b)
        if inside.sum() < 12:
            continue
        xs.append(((a + b) / 2 - (lo + hi) / 2) / half)
        counts.append(int(inside.sum()))
        tops.append(float(np.percentile(v[inside], 3)))
        bottoms.append(float(np.percentile(v[inside], 97)))
    band = float(np.median(np.array(bottoms) - np.array(tops))) if bottoms else float(np.ptp(v))
    if len(xs) < 6 or band <= 0:
        return None, band, 0.0
    x, top_y, bottom_y = np.array(xs), np.array(tops), np.array(bottoms)
    # Slices holding a sliver of a letter (the hook of a J, an end cut short) say little
    # about the line's edges.
    full = np.array(counts) >= 0.4 * float(np.median(counts))
    top_fit = _robust_quadratic(x[full], top_y[full], band)
    bottom_fit = _robust_quadratic(x[full], bottom_y[full], band)
    if top_fit is None or bottom_fit is None:
        return None, band, 0.0
    warp = {
        "top": [round(float(top_fit[1]) / band, 3), round(float(top_fit[0]) / band, 3)],
        "bottom": [round(float(bottom_fit[1]) / band, 3), round(float(bottom_fit[0]) / band, 3)],
    }
    # Lettering on a surface keeps its proportions: the ends stay within MAX_END_CHANGE of
    # the middle's height (a bigger difference is the drawing's own letter sizes).
    _limit_end_heights(warp)
    shared = (warp["top"][0] + warp["bottom"][0]) / 2
    tilt = -math.degrees(math.atan(shared * band / half))
    warp["top"][0] = round(warp["top"][0] - shared, 3)
    warp["bottom"][0] = round(warp["bottom"][0] - shared, 3)
    # Straight unless an edge departs from its straight chord or the two edges converge.
    bend = max(abs(warp["top"][1]), abs(warp["bottom"][1]))
    taper = abs(warp["top"][0] - warp["bottom"][0])
    if bend < MIN_BEND and taper < MIN_BEND:
        return None, band, tilt
    clamp = [[max(-1.5, min(1.5, c)) for c in warp[k]] for k in ("top", "bottom")]
    return {"top": clamp[0], "bottom": clamp[1]}, band, tilt


def _line_bands(v: np.ndarray) -> list[tuple[float, float]]:
    """Rows of lettering stacked across the line direction, as (v0, v1) bands.

    Ink rows separated by a clear empty gap are separate lines; thin bands (accents, dots,
    a stray flourish) join their nearest neighbour.
    """
    lo = float(v.min())
    counts = np.bincount(np.round(v - lo).astype(int))
    inked = counts > 0.02 * counts.max()
    bands: list[list[float]] = []
    start = None
    for i, on in enumerate([*inked, False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            bands.append([lo + start, lo + i])
            start = None
    tallest = max(b[1] - b[0] for b in bands)
    merged: list[list[float]] = []
    for band in bands:
        if merged and (
            band[1] - band[0] < 0.3 * tallest or merged[-1][1] - merged[-1][0] < 0.3 * tallest
        ):
            merged[-1][1] = band[1]
        else:
            merged.append(band)
    # A gap narrower than a tenth of the lines is drawing texture, not line spacing.
    lines: list[list[float]] = [merged[0]]
    for band in merged[1:]:
        if band[0] - lines[-1][1] < 0.1 * tallest:
            lines[-1][1] = band[1]
        else:
            lines.append(band)
    return [(b[0], b[1]) for b in lines]


def free_span(
    erased: np.ndarray, found: dict[str, Any], tolerance: float = 18.0
) -> tuple[float | None, float | None]:
    """How far the plain background behind the lettering reaches along its line, left and
    right of its centre (pixels): the room a longer name may take before it runs onto a
    frame edge or a neighbouring object. A side whose background is not plain even next
    to the letters (texture, a pattern) reports None: no limit can be read there.
    """
    mask = found["mask"]
    rad = math.radians(found["rotation"] or 0.0)
    axis = np.array([math.cos(rad), -math.sin(rad)])
    normal = np.array([-axis[1], axis[0]])
    lab = cv2.cvtColor(erased, cv2.COLOR_RGB2LAB).astype(np.float32)
    behind = lab[mask]
    reference = np.median(behind, axis=0)
    spread = float(np.median(np.linalg.norm(behind - reference, axis=1)))
    if spread > tolerance:
        return None, None  # no plain background behind the letters to follow
    limit = max(tolerance, 3 * spread)
    height, width = mask.shape
    half_h = found["h"] / 2
    across = np.linspace(-0.95 * half_h, 0.95 * half_h, 11)
    centre = np.array([found["cx"], found["cy"]])
    own = float(found["w"]) / 2

    def reach(direction: float) -> float:
        t = own
        misses = 0
        while t < max(width, height):
            points = centre + axis * direction * t + normal[None, :] * across[:, None]
            xs, ys = np.round(points[:, 0]).astype(int), np.round(points[:, 1]).astype(int)
            if (xs < 0).any() or (ys < 0).any() or (xs >= width).any() or (ys >= height).any():
                break
            plain = np.linalg.norm(lab[ys, xs] - reference, axis=1) < limit
            misses = 0 if plain.mean() >= 0.9 else misses + 1
            if misses >= 3:
                return float(t - 3)
            t += 1
        return float(t)

    left, right = reach(-1.0), reach(1.0)
    # The search starts at the letters' own end: a side stopped right there was never
    # plain (or the letters touch an edge), so it tells nothing.
    return (left if left > own + 2 else None), (right if right > own + 2 else None)


def measure(
    mask: np.ndarray,
    lettered: np.ndarray,
    keep_box: tuple[int, int, int, int] | None = None,
    erased: np.ndarray | None = None,
) -> dict[str, Any] | None:
    """Geometry and colours of one text's lettering (pixel units of ``mask``).

    ``keep_box`` (x0, y0, x1, y1): only pieces whose centre lies inside it count, so
    edge noise from the edit around the lettering is ignored. Returns centre (cx, cy),
    box (w, h) in the text's own unrotated frame, rotation (degrees counter-clockwise),
    curve (-1..1, positive arching up), letter_height, fill and outline colours and
    outline thickness; None when no lettering is found.
    """
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    if count <= 1:
        return None
    pieces = [
        i
        for i in range(1, count)
        if keep_box is None
        or (
            keep_box[0] <= centroids[i][0] <= keep_box[2]
            and keep_box[1] <= centroids[i][1] <= keep_box[3]
        )
    ]
    if not pieces:
        return None
    tallest = float(max(stats[i, cv2.CC_STAT_HEIGHT] for i in pieces))
    biggest = float(max(stats[i, cv2.CC_STAT_AREA] for i in pieces))
    # Letters: tall and solid enough; thin slivers and specks are edit noise.
    letters = [
        i
        for i in pieces
        if stats[i, cv2.CC_STAT_HEIGHT] >= 0.35 * tallest
        and stats[i, cv2.CC_STAT_AREA] >= 0.08 * biggest
    ]
    mask = np.isin(labels, letters)
    heights = stats[:, cv2.CC_STAT_HEIGHT]
    ys, xs = np.nonzero(mask)
    if len(xs) < 30:
        return None
    points = np.column_stack([xs, ys]).astype(np.float64)
    centre = points.mean(axis=0)
    cov = np.cov((points - centre).T)
    values, vectors = np.linalg.eigh(cov)
    axis = vectors[:, int(np.argmax(values))]
    spread = centroids[letters][:, 0].max() - centroids[letters][:, 0].min()
    if len(letters) >= 2 and spread > 0.5 * tallest:
        # Direction of the line of text: the tilt at which the line is thinnest (robust to
        # tall or descending letters such as "l" or "y", and to short texts like "16").
        found_axis = _letter_line_direction(*_separate_letters(mask, labels, letters, tallest))
        axis = (
            found_axis
            if found_axis is not None
            else _thinnest_direction(points[:: max(1, len(points) // 20000)])
        )
    elif values.max() < 2.5 * max(values.min(), 1e-6) or abs(axis[0]) < abs(axis[1]):
        axis = np.array([1.0, 0.0])  # one glyph or an upright blob: read it level
    if axis[0] < 0:
        axis = -axis
    normal = np.array([-axis[1], axis[0]])  # points down-ish in image coordinates
    u = (points - centre) @ axis
    v = (points - centre) @ normal
    # The arc: a parabola through the lettering's vertical middle along the line, taken
    # in slices so letters joined by their outlines still count.
    curve = 0.0
    length = float(u.max() - u.min())
    slices = 16
    edges = np.linspace(u.min(), u.max(), slices + 1)
    middles = [
        ((lo + hi) / 2, float((v[(u >= lo) & (u < hi)].max() + v[(u >= lo) & (u < hi)].min()) / 2))
        for lo, hi in zip(edges[:-1], edges[1:], strict=True)
        if ((u >= lo) & (u < hi)).sum() > 3
    ]
    bands = _line_bands(v)
    if len(middles) >= 6 and length > 2 * tallest and len(bands) == 1:
        a2 = float(np.polyfit([m[0] for m in middles], [m[1] for m in middles], 2)[0])
        # Arc angle ~ length / radius with radius 1 / (2 a); as a share of a quarter turn.
        curve = max(-1.0, min(1.0, (2 * a2 * length) / (math.pi / 2)))
        if abs(curve) < MIN_CURVE:
            curve = 0.0
    rotation = -math.degrees(math.atan2(axis[1], axis[0]))
    if abs(rotation) < 3:
        rotation = 0.0  # within drawing wobble: level
    # Fill and outline: deep inside the strokes versus along the edge.
    inside = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 3)
    deep = inside >= max(1.5, float(np.percentile(inside[mask], 80)))
    edge = mask & (inside <= 1.5)
    fill = np.median(lettered[deep], axis=0) if deep.any() else np.median(lettered[mask], axis=0)
    if erased is not None and _contrast(fill, np.median(erased[mask], axis=0)) < 3:
        # The core landed in a dim glow or shadow around thin letters: the letters' own
        # colour is where the drawing changed most.
        change = np.linalg.norm(lettered.astype(np.float32) - erased.astype(np.float32), axis=2)
        strongest = mask & (change >= 0.75 * np.percentile(change[mask], 99))
        if strongest.any():
            fill = np.median(lettered[strongest], axis=0)
    rim = np.median(lettered[edge], axis=0) if edge.any() else fill
    pair = np.array([[fill, rim]], dtype=np.uint8)
    lab = cv2.cvtColor(pair, cv2.COLOR_RGB2LAB).astype(np.float32)[0]
    outlined = float(np.linalg.norm(lab[0] - lab[1])) > 40
    stroke = 0.0
    if outlined:
        # Outline pixels (closer to the rim colour) per unit of outer contour length.
        near_rim = np.linalg.norm(lettered.astype(np.float32) - rim, axis=2) < np.linalg.norm(
            lettered.astype(np.float32) - fill, axis=2
        )
        contours, _ = cv2.findContours(
            mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE
        )
        perimeter = sum(cv2.arcLength(c, True) for c in contours)
        stroke = float((near_rim & mask).sum()) / max(perimeter, 1.0)
    width = float(u.max() - u.min())
    height = float(v.max() - v.min())
    lines: list[dict[str, Any]] = []
    if len(bands) > 1:
        for v0, v1 in bands:
            inside = (v >= v0) & (v <= v1)
            lu, lv = u[inside], v[inside]
            line_mask = np.zeros_like(mask)
            line_mask[ys[inside], xs[inside]] = True
            mid_u, mid_v = (lu.max() + lu.min()) / 2, (lv.max() + lv.min()) / 2
            lines.append(
                {
                    "cx": float(centre[0] + axis[0] * mid_u + normal[0] * mid_v),
                    "cy": float(centre[1] + axis[1] * mid_u + normal[1] * mid_v),
                    "w": float(lu.max() - lu.min()),
                    "h": float(lv.max() - lv.min()),
                    "mask": line_mask,
                }
            )
    # The tilt stays as read from the letters' feet and heads: an edge slope here may be
    # tall first letters (as in "Olivia"), not a turned line.
    warp, band, _ = envelope(u, v)
    if width < 2.5 * band or lines:
        warp = None  # too short to read a bend from, or stacked lines
    if lines:
        band = float(np.median([line["h"] for line in lines]))
        height_for_letters = band
    else:
        height_for_letters = height
    # Level or tilted text: its height across the line; arched text: the letters' own.
    tall = height_for_letters if curve == 0 else float(np.median(heights[letters]))
    letter_height = tall - 2 * stroke
    return {
        "cx": float(
            centre[0] + axis[0] * (u.max() + u.min()) / 2 + normal[0] * (v.max() + v.min()) / 2
        ),
        "cy": float(
            centre[1] + axis[1] * (u.max() + u.min()) / 2 + normal[1] * (v.max() + v.min()) / 2
        ),
        "w": width,
        "h": height,
        "rotation": round(rotation, 1) if abs(rotation) >= 1 else 0.0,
        "curve": round(curve, 2),
        # The bent shape the letters follow (None when straight) and the straight band
        # height of the letters (with outline) inside that shape.
        "warp": warp,
        "band": band,
        "letter_height": max(1.0, letter_height),
        "fill": _hex(fill),
        "outline": _hex(rim) if outlined else "",
        "stroke": stroke,
        "mask": mask,  # the lettering's own pixels (for font matching)
        # Stacked lines (two or more), each with its own centre, size and pixels.
        "lines": lines,
    }


def to_placement(
    found: dict[str, Any],
    layer_id: str,
    to_canvas: tuple[float, float, float],
    canvas: tuple[int, int],
    extra: dict[str, Any],
) -> dict[str, Any]:
    """A text placement (0-1000 canvas scale) from a measurement in lettered-image pixels.

    ``to_canvas`` maps a lettered-image pixel p to canvas pixels as p * scale + (dx, dy).
    The box gets a little room around the lettering so our font still fits it.
    """
    scale, dx, dy = to_canvas
    width, height = canvas
    cx, cy = found["cx"] * scale + dx, found["cy"] * scale + dy
    w, h = found["w"] * scale * 1.12, found["h"] * scale * 1.15
    letter = found["letter_height"] * scale
    w, h = min(w, width), min(h, height)
    x0 = min(max(cx - w / 2, 0.0), width - w)
    y0 = min(max(cy - h / 2, 0.0), height - h)
    placement: dict[str, Any] = {
        "layer_id": layer_id,
        "x": round(x0 / width * 1000),
        "y": round(y0 / height * 1000),
        "w": round(w / width * 1000),
        "h": round(h / height * 1000),
        "text_height": round(letter / height * 1000),
        "rotation": found["rotation"],
        "curve": found["curve"],
        "color": found["fill"],
        "align": "center",
    }
    if found["outline"] and found["stroke"] > 0:
        placement["stroke_color"] = found["outline"]
        placement["stroke_ratio"] = round(
            min(0.4, found["stroke"] / max(found["letter_height"], 1)), 3
        )
    return placement | extra
