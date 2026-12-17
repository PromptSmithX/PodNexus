"""Pick the font whose letter shapes best match the lettering Muse drew.

Each candidate font sets the same sample text at the measured height, tilt and arc, with
the same outline, through the real composer; the silhouette that overlaps the drawn
lettering most wins. Gemini only shortlists fonts of the right style; the choice is
measured.
"""

import io
import math
from dataclasses import dataclass
from functools import cache
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.artwork.composer import ComposeLayer, compose, font_path
from app.artwork.contracts import Canvas, LayerSpecV1

WEIGHTS = (0.0, 0.03, 0.06)
TILTS = (-4.0, -2.0, 2.0, 4.0)
# Below this overlap the drawn lettering is not like any of our fonts: flag it.
POOR_MATCH = 0.45
# Letters leaning differently from the drawing (upright against italic) lose this much
# score per unit of shear beyond SLANT_SLACK.
SLANT_PENALTY = 1.0
SLANT_SLACK = 0.05
SHEARS = np.arange(-0.2, 0.61, 0.025)


# Extra letter weight is a stroke of ``weight * size`` drawn on both sides of every stem.
# Rule: the stem (the face's own plus the extra) stays under MAX_STEM of the font size, so
# counters and the gaps between letters stay open (a bold or black face gets no extra
# weight), and small lettering (under SMALL_FONT_PX) gets at most SMALL_MAX_WEIGHT because
# a pixel or two of stroke is already a large share of a thin letter there.
MAX_STEM = 0.16
SMALL_FONT_PX = 80.0
SMALL_MAX_WEIGHT = 0.02


@cache
def stem_ratio(font_id: str) -> float:
    """The face's own stem thickness as a share of its font size (regular ~0.09, bold
    ~0.16+, black ~0.2+), read from the middle row of a capital I."""
    probe = 200
    font = ImageFont.truetype(str(font_path(font_id)), probe)
    left, top, right, bottom = font.getbbox("I")
    image = Image.new("L", (int(right - left) + 8, int(bottom - top) + 8))
    ImageDraw.Draw(image).text((4 - left, 4 - top), "I", font=font, fill=255)
    row = np.asarray(image)[image.height // 2] > 127
    longest = run = 0
    for ink in row:
        run = run + 1 if ink else 0
        longest = max(longest, run)
    return longest / probe


def cap_weight(font_id: str, size_px: float, weight: float) -> float:
    """``weight`` limited so the strokes never merge (see MAX_STEM, SMALL_MAX_WEIGHT)."""
    try:
        room = (MAX_STEM - stem_ratio(font_id)) / 2
    except (ValueError, OSError, KeyError):
        room = SMALL_MAX_WEIGHT
    limit = max(0.0, room)
    if size_px < SMALL_FONT_PX:
        limit = min(limit, SMALL_MAX_WEIGHT)
    return min(weight, limit)


@dataclass
class FontMatch:
    font_id: str
    letter_weight: float
    size_px: float  # font size in lettered-image pixels
    score: float  # soft overlap 0-1
    rotation: float = 0.0  # degrees counter-clockwise, refined by matching


def _soft(mask: np.ndarray, sigma: float) -> np.ndarray:
    return cv2.GaussianBlur(mask.astype(np.float32), (0, 0), max(0.8, sigma))


def overlap(a: np.ndarray, b: np.ndarray, sigma: float) -> float:
    """Soft intersection over union, after moving b's centre of mass onto a's."""
    ya, xa = np.nonzero(a)
    yb, xb = np.nonzero(b)
    if len(xa) == 0 or len(xb) == 0:
        return 0.0
    shift = (round(ya.mean() - yb.mean()), round(xa.mean() - xb.mean()))
    b = np.roll(b, shift, axis=(0, 1))
    sa, sb = _soft(a, sigma), _soft(b, sigma)
    union = float(np.maximum(sa, sb).sum())
    return float(np.minimum(sa, sb).sum()) / union if union else 0.0


def font_size_for(font_id: str, text: str, ink_height: float) -> float:
    """Font size whose ink height for ``text`` (no outline) is ``ink_height`` px."""
    font = ImageFont.truetype(str(font_path(font_id)), 100)
    top, bottom = font.getbbox(text)[1], font.getbbox(text)[3]
    return ink_height / max(1, bottom - top) * 100


def render_mask(
    font_id: str,
    text: str,
    size: float,
    weight: float,
    found: dict[str, Any],
    stroke_px: float,
    shape: tuple[int, int],
    centre: tuple[float, float],
) -> np.ndarray:
    """Silhouette (fill plus outline) of ``text`` set like the measured lettering."""
    height, width = shape
    font_px = max(6, round(size))
    box_w = min(width, max(round(found["w"] * 2.2), font_px * len(text)))
    box_h = min(height, max(round(found["h"] * 2.0), font_px * 2))
    spec = LayerSpecV1.model_validate(
        {
            "id": "t",
            "order": 1,
            "type": "text",
            "label": "Sample",
            "framing": "box",
            "role": "personalization",
            "box": {
                "x": max(0, round(centre[0] - box_w / 2)),
                "y": max(0, round(centre[1] - box_h / 2)),
                "w": box_w,
                "h": box_h,
            },
            "max_length": max(1, len(text)),
            "font_id": font_id,
            "color": "#ffffff",
            "strokes": [{"color": "#ffffff", "width": max(1, round(stroke_px))}]
            if stroke_px >= 1
            else [],
            "rotation": found["rotation"] or None,
            "curve": found["curve"] or None,
            "warp": found.get("warp"),
            "letter_weight": weight or None,
            "max_font_px": font_px,
        }
    )
    png = compose(
        [ComposeLayer(spec)],
        Canvas(width=width, height=height),
        choices={},
        texts={"t": text},
        photo="none",
    )
    return np.asarray(Image.open(io.BytesIO(png)).getchannel("A")) > 127


def _extent(mask: np.ndarray, rotation: float) -> float:
    """Thickness of the line of lettering across its direction (rotation: degrees CCW)."""
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return 0.0
    a = math.radians(-rotation)
    v = -math.sin(a) * xs + math.cos(a) * ys
    return float(np.percentile(v, 99) - np.percentile(v, 1))


def slant(mask: np.ndarray, rotation: float) -> float:
    """How far the letters lean (shear: horizontal shift per unit of height, positive
    leaning right like italics), read in the line's own frame: the shear that makes the
    letters' upright strokes stack into the sharpest columns."""
    ys, xs = np.nonzero(mask)
    if len(xs) < 30:
        return 0.0
    if len(xs) > 40000:
        pick = np.linspace(0, len(xs) - 1, 40000).astype(int)
        xs, ys = xs[pick], ys[pick]
    a = math.radians(-rotation)
    u = math.cos(a) * xs + math.sin(a) * ys
    v = -math.sin(a) * xs + math.cos(a) * ys
    v = v - v.mean()
    best, sharpest = 0.0, -1.0
    for shear in SHEARS:
        position = u + shear * v
        position = position - position.min()
        # Each pixel split between its two nearest columns: no rounding favourites.
        index = np.floor(position).astype(int)
        part = position - index
        columns = np.bincount(index, 1 - part, minlength=index.max() + 2) + np.bincount(
            index + 1, part, minlength=index.max() + 2
        )
        sharpness = float((columns**2).sum())
        if sharpness > sharpest:
            best, sharpest = float(shear), sharpness
    return best


def best_font(
    target: np.ndarray,
    found: dict[str, Any],
    text: str,
    candidates: list[str],
    refine_tilt: bool = False,
) -> FontMatch | None:
    """The candidate font and letter weight whose silhouette matches ``target`` best.

    The text is set as measured (bend, and level text stays level). Only for a line known
    to be turned (``refine_tilt``) is its measured angle refined by a few degrees.

    ``target`` is the drawn lettering's mask (lettered-image pixels) and ``found`` its
    measurement from text_measure.measure.
    """
    ys, xs = np.nonzero(target)
    if len(xs) < 30 or not text:
        return None
    margin = round(max(found["w"], found["h"]) * 0.8)
    x0, y0 = max(0, int(xs.min()) - margin), max(0, int(ys.min()) - margin)
    x1 = min(target.shape[1], int(xs.max()) + margin + 1)
    y1 = min(target.shape[0], int(ys.max()) + margin + 1)
    crop = target[y0:y1, x0:x1]
    centre = (found["cx"] - x0, found["cy"] - y0)
    stroke = float(found.get("stroke") or 0.0)
    # The drawn ink height without its outline: the straight band of bent text, else the
    # line's height (or one letter's for an arc).
    if found.get("warp"):
        ink = float(found.get("band") or found["h"]) - 2 * stroke
    else:
        ink = (
            found["h"] if not found["curve"] else found["letter_height"] + 2 * stroke
        ) - 2 * stroke
    sigma = 0.04 * max(ink, 1.0)
    drawn_slant = slant(crop, float(found["rotation"] or 0.0))

    def attempt(font_id: str, rotation: float, weight: float, size: float | None) -> FontMatch:
        setting = {**found, "rotation": rotation}
        if size is None:
            size = font_size_for(font_id, text, max(ink, 4.0))
        mask = render_mask(font_id, text, size, weight, setting, stroke, crop.shape, centre)
        # Calibrate: same line thickness as the drawing (outline included), then redraw.
        wanted, rendered = _extent(crop, rotation), _extent(mask, rotation)
        if rendered > 0 and abs(rendered - wanted) > 0.02 * wanted:
            size *= wanted / rendered
            mask = render_mask(font_id, text, size, weight, setting, stroke, crop.shape, centre)
        lean = abs(slant(mask, rotation) - drawn_slant)
        score = overlap(crop, mask, sigma) - SLANT_PENALTY * max(0.0, lean - SLANT_SLACK)
        return FontMatch(font_id, weight, size, score, rotation)

    def safe(*args: Any) -> FontMatch | None:
        try:
            return attempt(*args)
        except (ValueError, OSError):
            return None

    base = float(found["rotation"] or 0.0)
    scored = [m for f in dict.fromkeys(candidates) if (m := safe(f, base, 0.0, None))]
    if not scored:
        return None
    scored.sort(key=lambda item: item.score, reverse=True)
    leaders = scored[:4]
    if refine_tilt and base != 0:
        leaders = [
            max(
                [item]
                + [m for offset in TILTS if (m := safe(item.font_id, base + offset, 0.0, None))],
                key=lambda m: m.score,
            )
            for item in leaders
        ]
        leaders.sort(key=lambda item: item.score, reverse=True)
    best = leaders[0]
    for item in leaders[:3]:  # how heavy the drawn letters are: try thickening
        for weight in WEIGHTS[1:]:
            if cap_weight(item.font_id, item.size_px, weight) < weight:
                continue  # would merge the strokes
            m = safe(item.font_id, item.rotation, weight, None)
            if m is not None and m.score > best.score:
                best = m
    return best
