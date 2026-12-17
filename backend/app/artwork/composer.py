"""Deterministic QA renderer for the supported Layra layer subset."""

import colorsys
import math
from dataclasses import dataclass, field
from importlib import import_module
from io import BytesIO
from pathlib import Path
from typing import TypedDict

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.artwork.contracts import Canvas, LayerSpecV1, TextWarpV1

FONT_DIR = Path(__file__).with_name("fonts")


def font_path(font_id: str) -> Path:
    registry = import_module("app.artwork.fonts_registry")
    entry = registry.APPROVED_FONTS[font_id]
    if isinstance(entry, (str, Path)):
        return Path(entry)
    if isinstance(entry, dict):
        return Path(entry.get("path") or entry.get("ttf_path") or FONT_DIR / "geist-regular.ttf")
    return Path(getattr(entry, "path", getattr(entry, "ttf_path", FONT_DIR / "geist-regular.ttf")))


def png(image: Image.Image) -> bytes:
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def jpeg(data: bytes) -> bytes:
    source = Image.open(BytesIO(data))
    if source.mode in {"RGBA", "LA", "P"}:
        rgba = source.convert("RGBA")
        image = Image.new("RGB", rgba.size, "white")
        image.paste(rgba, mask=rgba.getchannel("A"))
    else:
        image = source.convert("RGB")
    image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
    output = BytesIO()
    image.save(output, "JPEG", quality=95, subsampling=0)
    return output.getvalue()


@dataclass
class ComposeLayer:
    spec: LayerSpecV1
    asset: bytes | None = None
    options: dict[str, bytes] = field(default_factory=dict)
    task_key: str | None = None
    # Asset ids behind ``asset`` and ``options`` (by option key, "" for the single asset).
    asset_ids: dict[str, str] = field(default_factory=dict)


class PreviewInputs(TypedDict):
    choices: dict[str, str]
    texts: dict[str, str]
    photo: str


def fit_max_length(layer: LayerSpecV1, dpi: int | None) -> LayerSpecV1:
    """The longest text (in capital W's) the box still prints at 8pt or more; never below
    the sample, the longest preset phrase (each must stay pickable) or 6 characters."""
    if layer.type != "text" or not layer.box or not layer.font_id or not layer.max_length:
        return layer
    minimum = 8 * dpi / 72 if dpi else 14
    max_len = layer.max_length
    # The sample was lettered in this box, so it fits too.
    floor = max([6, len(layer.sample_text or ""), *(len(p) for p in layer.presets)])
    while max_len > floor:
        try:
            _, size = text_font(layer, "W" * max_len)
        except ValueError:
            max_len -= 1
            continue
        if size >= minimum:
            break
        max_len -= 1
    if max_len == layer.max_length:
        return layer
    return layer.model_copy(update={"max_length": max_len})


def sample_text(spec: LayerSpecV1) -> str:
    """Sample customer text; never the field label itself (e.g. "Choose Quote")."""
    if spec.presets:
        return spec.presets[0]  # the buyer's default phrase
    if spec.sample_text:
        return spec.sample_text
    hint = f"{spec.id} {spec.role} {spec.label}".casefold()
    if "left" in hint and "name" in hint:
        return "Sarah"
    if "right" in hint and "name" in hint:
        return "Emily"
    if "name" in hint:
        return "Emily"
    if "subtitle" in hint or "quote" in hint or "message" in hint or "saying" in hint:
        return "Made With Love"
    if "header" in hint or "title" in hint:
        return "Forever Memories"
    if "year" in hint or "date" in hint:
        return "2026"
    return spec.label


def preview_inputs(layers: list[ComposeLayer]) -> PreviewInputs:
    """Stable sample inputs, also reproducible from the exported manifest."""
    return {
        "choices": {
            item.spec.id: item.spec.default or "" for item in layers if item.spec.type == "choice"
        },
        "texts": {
            item.spec.id: sample_text(item.spec)[: item.spec.max_length]
            for item in layers
            if item.spec.type == "text"
        },
        "photo": "portrait" if any(item.spec.type == "photo" for item in layers) else "none",
    }


def synthetic_photo(kind: str) -> Image.Image:
    size = (120, 160) if kind == "portrait" else (160, 120)
    image = Image.new("RGBA", size)
    image.putdata(
        [
            (x * 255 // size[0], y * 255 // size[1], 130, 255)
            for y in range(size[1])
            for x in range(size[0])
        ]
    )
    ImageDraw.Draw(image).ellipse((20, 20, 90, 90), fill="#f0c060")
    return image


def at_size(spec: LayerSpecV1, size: int) -> LayerSpecV1:
    """Outlines in proportion to the font size actually used.

    Outline widths are set for ``max_font_px``; text shrunk to fit its box keeps the
    same outline-to-letter ratio instead of thick outlines merging small letters.
    """
    if not spec.max_font_px or size >= spec.max_font_px or not spec.strokes:
        return spec
    factor = size / spec.max_font_px
    strokes = [
        stroke.model_copy(update={"width": max(1, round(stroke.width * factor))})
        for stroke in spec.strokes
    ]
    return spec.model_copy(update={"strokes": strokes})


MIN_TEXT_CONTRAST = 3.0
MIN_OPAQUE_SHARE = 0.25  # of the box that must already hold art for a background to exist
LIGHT_TEXT, DARK_TEXT = "#F8F5F0", "#231A12"


def relative_luminance(rgb: np.ndarray) -> np.ndarray:
    """WCAG relative luminance of sRGB values in 0..1 (last axis: r, g, b)."""
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    return np.asarray(linear @ np.array([0.2126, 0.7152, 0.0722]))


def contrast_ratio(a: float, b: float) -> float:
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def _hex_luminance(color: str) -> float:
    rgb = np.array([int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)])
    return float(relative_luminance(rgb))


def box_background(region: np.ndarray) -> float | None:
    """Median luminance of the art already drawn in an RGBA ``region`` (opaque pixels only);
    None when less than MIN_OPAQUE_SHARE of it holds art."""
    opaque = region[:, :, 3] >= 128
    if opaque.size == 0 or opaque.mean() < MIN_OPAQUE_SHARE:
        return None
    return float(np.median(relative_luminance(region[:, :, :3][opaque] / 255.0)))


def text_contrast(spec: LayerSpecV1, background: float) -> float:
    """Best contrast of the text fill or any of its outlines against the background."""
    colors = [spec.color, *(stroke.color for stroke in spec.strokes)]
    return max(
        (contrast_ratio(_hex_luminance(c), background) for c in colors if c),
        default=0.0,
    )


def readable_text_spec(spec: LayerSpecV1, background: float | None) -> LayerSpecV1:
    """``spec`` with a fill that reads on the art below it (deterministic).

    Unchanged when the fill or an outline already has contrast >= MIN_TEXT_CONTRAST with
    the box's median background. Otherwise the fill keeps its hue and saturation with its
    lightness moved to the far side of the background (light on dark, dark on light); if
    that is still short, near-white / near-black. The plan's palette is not available here.
    """
    if background is None or not spec.color or text_contrast(spec, background) >= MIN_TEXT_CONTRAST:
        return spec
    dark_bg = background < 0.18
    neutral = LIGHT_TEXT if dark_bg else DARK_TEXT
    red, green, blue = (int(spec.color[i : i + 2], 16) / 255 for i in (1, 3, 5))
    hue, lightness, saturation = colorsys.rgb_to_hls(red, green, blue)
    r, g, b = colorsys.hls_to_rgb(hue, 0.93 if dark_bg else 0.12, min(saturation, 0.5))
    tinted = f"#{round(r * 255):02X}{round(g * 255):02X}{round(b * 255):02X}"
    color = (
        tinted
        if contrast_ratio(_hex_luminance(tinted), background) >= MIN_TEXT_CONTRAST
        else neutral
    )
    return spec.model_copy(update={"color": color})


def _bold_px(spec: LayerSpecV1, size: int) -> int:
    """Letter thickening in px: the fill drawn with an outline of its own colour."""
    return round((spec.letter_weight or 0.0) * size)


def _glyph_mode(spec: LayerSpecV1) -> bool:
    """Letters laid out one by one (spacing or an arc); plain text keeps font kerning."""
    return bool(spec.letter_spacing) or bool(spec.curve)


def _text_extent(
    font: ImageFont.FreeTypeFont, size: int, text: str, spec: LayerSpecV1
) -> tuple[float, float]:
    """Width and height the text needs in its box (before the layer's rotation)."""
    spec = at_size(spec, size)
    stroke = sum(s.width for s in spec.strokes) + _bold_px(spec, size)
    if spec.warp is not None:
        # Bent text needs the height of its whole bent shape.
        width, height = _text_extent(font, size, text, spec.model_copy(update={"warp": None}))
        return width, height * spec.warp.span()
    if not _glyph_mode(spec):
        bounds = font.getbbox(text, stroke_width=stroke)
        return bounds[2] - bounds[0], bounds[3] - bounds[1]
    glyph_h, _ = _band(font, text, stroke)
    length = _arc_length(font, size, text, spec)
    theta = abs(spec.curve or 0.0) * math.pi / 2
    if theta < 1e-3:
        return length + 2 * stroke, glyph_h
    radius = length / theta
    half = theta / 2
    width = 2 * radius * math.sin(half) + glyph_h * math.sin(half) + 2 * stroke
    return width, radius * (1 - math.cos(half)) + glyph_h


def _band(font: ImageFont.FreeTypeFont, text: str, stroke: int) -> tuple[int, int]:
    """Height of the text's own ink with its outline, and its baseline from the band top.

    The letters' real extent (not the font's line height), so laid-out letters fit their
    box at the same size as plain text.
    """
    _, top, _, bottom = font.getbbox(text, anchor="ls")
    return int(bottom - top) + 2 * stroke, int(-top) + stroke


def _advances(font: ImageFont.FreeTypeFont, size: int, text: str, spec: LayerSpecV1) -> list[float]:
    gap = (spec.letter_spacing or 0.0) * size
    return [font.getlength(ch) + (gap if i < len(text) - 1 else 0.0) for i, ch in enumerate(text)]


def _arc_length(font: ImageFont.FreeTypeFont, size: int, text: str, spec: LayerSpecV1) -> float:
    return float(sum(_advances(font, size, text, spec)))


def text_font(spec: LayerSpecV1, text: str) -> tuple[ImageFont.FreeTypeFont, int]:
    """The largest font size (up to max_font_px) whose text fits the box."""
    assert spec.box is not None and spec.font_id is not None
    path = str(font_path(spec.font_id))
    low, high = 1, min(spec.box.h, spec.max_font_px or spec.box.h)
    best: tuple[ImageFont.FreeTypeFont, int] | None = None
    while low <= high:  # the extent grows with the size: binary search
        size = (low + high) // 2
        font = ImageFont.truetype(path, size)
        width, height = _text_extent(font, size, text, spec)
        if width <= spec.box.w and height <= spec.box.h:
            best, low = (font, size), size + 1
        else:
            high = size - 1
    if best is None:
        raise ValueError("text does not fit")
    return best


# Space between stacked lines, as a share of the font size.
LINE_GAP = 0.15


def line_splits(text: str, max_lines: int) -> list[list[str]]:
    """The text as one line, and every way to break it at spaces into up to max_lines."""
    words = text.split(" ")
    options = [[text]]
    if max_lines >= 2:
        for i in range(1, len(words)):
            options.append([" ".join(words[:i]), " ".join(words[i:])])
    if max_lines >= 3:
        for i in range(1, len(words)):
            for j in range(i + 1, len(words)):
                options.append([" ".join(words[:i]), " ".join(words[i:j]), " ".join(words[j:])])
    return [lines for lines in options if all(lines)]


def _block_extent(
    font: ImageFont.FreeTypeFont, size: int, lines: list[str], spec: LayerSpecV1
) -> tuple[float, float]:
    """Width and height of stacked lines (one line: the text's own extent)."""
    if len(lines) == 1:
        return _text_extent(font, size, lines[0], spec)
    straight = spec.model_copy(update={"warp": None})
    extents = [_text_extent(font, size, line, straight) for line in lines]
    height = sum(h for _, h in extents) + LINE_GAP * size * (len(lines) - 1)
    return max(w for w, _ in extents), height * (spec.warp.span() if spec.warp else 1.0)


def text_layout(spec: LayerSpecV1, text: str) -> tuple[ImageFont.FreeTypeFont, int, list[str]]:
    """Font, size and lines: of the ways to break the text (up to max_lines), the one
    with the largest letters that fit the box; fewer lines win a near tie."""
    if (spec.max_lines or 1) <= 1 or " " not in text:
        font, size = text_font(spec, text)
        return font, size, [text]
    assert spec.box is not None and spec.font_id is not None
    path = str(font_path(spec.font_id))
    best: tuple[ImageFont.FreeTypeFont, int, list[str]] | None = None
    for lines in line_splits(text, spec.max_lines or 1):
        low, high = 1, min(spec.box.h, spec.max_font_px or spec.box.h)
        found: tuple[ImageFont.FreeTypeFont, int] | None = None
        while low <= high:
            size = (low + high) // 2
            font = ImageFont.truetype(path, size)
            width, height = _block_extent(font, size, lines, spec)
            if width <= spec.box.w and height <= spec.box.h:
                found, low = (font, size), size + 1
            else:
                high = size - 1
        if found is None:
            continue
        # Balanced breaks read better: an extra line must buy clearly larger letters.
        if best is None or found[1] > best[1] * (1.05 if len(lines) > len(best[2]) else 1.0):
            best = (found[0], found[1], lines)
    if best is None:
        raise ValueError("text does not fit")
    return best


def _draw_line(
    tile: Image.Image, font: ImageFont.FreeTypeFont, font_size: int, text: str, spec: LayerSpecV1
) -> None:
    """One line of text centred in ``tile`` (aligned left, right or centre)."""
    if _glyph_mode(spec):
        _draw_glyphs(tile, font, font_size, text, spec)
        return
    draw = ImageDraw.Draw(tile)
    bold = _bold_px(spec, font_size)
    stroke_width = sum(stroke.width for stroke in spec.strokes) + bold
    bounds = font.getbbox(text, stroke_width=stroke_width)
    width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
    x = (
        0
        if spec.align == "left"
        else tile.width - width
        if spec.align == "right"
        else (tile.width - width) / 2
    )
    y = (tile.height - height) / 2
    cumulative = stroke_width
    for stroke in reversed(spec.strokes):
        draw.text(
            (x - bounds[0], y - bounds[1]),
            text,
            font=font,
            fill=spec.color,
            stroke_width=cumulative,
            stroke_fill=stroke.color,
        )
        cumulative -= stroke.width
    draw.text(
        (x - bounds[0], y - bounds[1]),
        text,
        font=font,
        fill=spec.color,
        stroke_width=bold,
        stroke_fill=spec.color if bold else None,
    )


def _draw_glyphs(
    tile: Image.Image, font: ImageFont.FreeTypeFont, size: int, text: str, spec: LayerSpecV1
) -> None:
    """Letters one by one along a line or an arc, centred in the tile.

    Every outline pass is drawn for all letters before the next, so a letter's outline
    never covers its neighbour's fill.
    """
    bold = _bold_px(spec, size)
    stroke = sum(s.width for s in spec.strokes) + bold
    glyph_h, baseline = _band(font, text, stroke)
    advances = _advances(font, size, text, spec)
    length = float(sum(advances))
    width, height = _text_extent(font, size, text, spec)
    bend = spec.curve or 0.0
    theta = abs(bend) * math.pi / 2
    left = (
        0.0
        if spec.align == "left"
        else tile.width - width
        if spec.align == "right"
        else (tile.width - width) / 2
    )
    cx = left + width / 2
    top = (tile.height - height) / 2
    places: list[tuple[str, float, float, float]] = []  # letter, centre x, centre y, degrees
    run = 0.0
    for ch, advance in zip(text, advances, strict=True):
        middle = run + font.getlength(ch) / 2
        run += advance
        if theta < 1e-3:
            places.append((ch, cx - length / 2 + middle, top + glyph_h / 2, 0.0))
            continue
        radius = length / theta
        phi = (middle / length - 0.5) * theta
        drop = radius * (1 - math.cos(phi))
        sag = radius * (1 - math.cos(theta / 2))
        x = cx + radius * math.sin(phi)
        if bend > 0:  # arching up: the ends sit lower
            places.append((ch, x, top + glyph_h / 2 + drop, -math.degrees(phi)))
        else:  # sagging: the ends sit higher
            places.append((ch, x, top + glyph_h / 2 + sag - drop, math.degrees(phi)))
    passes: list[tuple[int, str]] = []
    cumulative = stroke
    for outline in reversed(spec.strokes):
        passes.append((cumulative, outline.color))
        cumulative -= outline.width
    passes.append((bold, spec.color or "") if bold else (0, ""))
    for width_px, outline_color in passes:
        for ch, x, y, degrees in places:
            if ch.isspace():
                continue
            side = int(math.ceil(font.getlength(ch) + glyph_h)) + 2 * stroke + 4
            glyph = Image.new("RGBA", (side, side))
            ImageDraw.Draw(glyph).text(
                (side / 2, side / 2 - glyph_h / 2 + baseline),
                ch,
                font=font,
                fill=spec.color,
                anchor="ms",
                stroke_width=width_px,
                stroke_fill=outline_color or None,
            )
            if degrees:
                glyph = glyph.rotate(degrees, resample=Image.Resampling.BICUBIC)
            tile.alpha_composite(glyph, (round(x - side / 2), round(y - side / 2)))


def warp_tile(tile: Image.Image, warp: TextWarpV1) -> Image.Image:
    """Bend the straight lettering in ``tile`` into the warp's shape, in place of the tile.

    Each column of the lettering's band [top, bottom] is stretched onto the bent band at
    the same position along the text; the text stays centred where it was.
    """
    rgba = np.asarray(tile, dtype=np.float32)
    alpha = rgba[:, :, 3]
    ys, xs = np.nonzero(alpha > 8)
    if len(xs) == 0:
        return tile
    x0, x1, y0, y1 = float(xs.min()), float(xs.max()) + 1, float(ys.min()), float(ys.max()) + 1
    band, half = y1 - y0, max(1.0, (x1 - x0) / 2)
    centre_x, centre_y = (x0 + x1) / 2, (y0 + y1) / 2
    height, width = alpha.shape
    u = np.clip((np.arange(width, dtype=np.float32) - centre_x) / half, -1.0, 1.0)
    top = centre_y + band * (-0.5 + warp.top[0] * u + warp.top[1] * u * u)
    bottom = centre_y + band * (0.5 + warp.bottom[0] * u + warp.bottom[1] * u * u)
    # Keep the bent shape centred on the straight one.
    shift = (float(top.min()) + float(bottom.max())) / 2 - centre_y
    top, bottom = top - shift, bottom - shift
    grid_y = np.arange(height, dtype=np.float32)[:, None]
    share = (grid_y - top[None, :]) / np.maximum(bottom - top, 1.0)[None, :]
    map_y = (y0 + share * band).astype(np.float32)
    map_x = np.broadcast_to(np.arange(width, dtype=np.float32)[None, :], (height, width)).copy()
    # Premultiplied, so edges blend without dark fringes.
    premultiplied = rgba.copy()
    premultiplied[:, :, :3] *= alpha[:, :, None] / 255.0
    bent = cv2.remap(
        premultiplied,
        map_x,
        map_y,
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0, 0),
    )
    out_alpha = bent[:, :, 3:4]
    bent[:, :, :3] = np.where(
        out_alpha > 0, bent[:, :, :3] * 255.0 / np.maximum(out_alpha, 1e-3), 0
    )
    return Image.fromarray(np.clip(bent, 0, 255).astype(np.uint8))


def compose(
    layers: list[ComposeLayer],
    canvas: Canvas,
    *,
    choices: dict[str, str],
    texts: dict[str, str],
    photo: str | None,
) -> bytes:
    specs = {layer.spec.id: layer.spec for layer in layers}
    for key, value in choices.items():
        if key not in specs or value not in {o.key for o in specs[key].options}:
            raise ValueError("unknown choice")
    for key, value in texts.items():
        if (
            key not in specs
            or specs[key].type != "text"
            or len(value) > (specs[key].max_length or 0)
            or (specs[key].presets and value not in specs[key].presets)
            or "\n" in value
            or "\r" in value
        ):
            raise ValueError("invalid text")
    if photo not in (None, "none", "portrait", "landscape"):
        raise ValueError("invalid synthetic photo")
    output = Image.new("RGBA", (canvas.width, canvas.height))
    for item in sorted(layers, key=lambda item: item.spec.order):
        spec = item.spec
        box = spec.box
        size = (
            (box.w, box.h)
            if (spec.framing == "box" or spec.type == "photo") and box
            else output.size
        )
        xy = (box.x, box.y) if (spec.framing == "box" or spec.type == "photo") and box else (0, 0)
        if spec.type == "text":
            assert box is not None
            text = texts.get(spec.id, "")
            if not text:
                continue
            text = (
                text.upper()
                if spec.text_transform == "upper"
                else text.lower()
                if spec.text_transform == "lower"
                else text
            )
            font, font_size, lines = text_layout(spec, text)
            spec = at_size(spec, font_size)
            below = np.asarray(output.crop((box.x, box.y, box.x + box.w, box.y + box.h)))
            spec = readable_text_spec(spec, box_background(below))
            tile = Image.new("RGBA", (box.w, box.h))
            if len(lines) == 1:
                _draw_line(tile, font, font_size, text, spec)
            else:
                # Stacked lines, each in its own band, the block centred in the box.
                straight = spec.model_copy(update={"warp": None})
                heights = [
                    math.ceil(_text_extent(font, font_size, line, straight)[1]) for line in lines
                ]
                gap = round(LINE_GAP * font_size)
                top = (box.h - sum(heights) - gap * (len(lines) - 1)) // 2
                for line, line_h in zip(lines, heights, strict=True):
                    band = Image.new("RGBA", (box.w, max(1, line_h)))
                    _draw_line(band, font, font_size, line, spec)
                    tile.alpha_composite(band, (0, max(0, top)))
                    top += line_h + gap
            if spec.warp is not None:
                tile = warp_tile(tile, spec.warp)
            if spec.rotation:
                # Turn around the box centre; the turned tile may reach past the box.
                turned = tile.rotate(spec.rotation, resample=Image.Resampling.BICUBIC, expand=True)
                left = box.x + (box.w - turned.width) // 2
                top = box.y + (box.h - turned.height) // 2
                layer_tile = Image.new("RGBA", output.size)
                layer_tile.paste(turned, (left, top))
                output.alpha_composite(layer_tile)
            else:
                output.alpha_composite(tile, (box.x, box.y))
            continue
        data = (
            item.options.get(choices.get(spec.id, spec.default or ""))
            if spec.type == "choice"
            else item.asset
        )
        if data is None:
            raise ValueError(f"missing layer bytes: {spec.id}")
        image = Image.open(BytesIO(data)).convert("RGBA")
        if image.size != size:
            raise ValueError(f"incorrect layer dimensions: {spec.id}")
        if spec.type == "photo":
            if photo in (None, "none"):
                continue
            assert box is not None
            fitted = ImageOps.fit(
                synthetic_photo(str(photo)), size, method=Image.Resampling.LANCZOS
            )
            fitted.putalpha(image.getchannel("A"))
            image = fitted
        output.alpha_composite(image, xy)
    return png(output)
