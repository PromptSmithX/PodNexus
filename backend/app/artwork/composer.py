"""Deterministic QA renderer for the supported Layra layer subset."""

from dataclasses import dataclass, field
from importlib import import_module
from io import BytesIO
from pathlib import Path
from typing import TypedDict

from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.artwork.contracts import Canvas, LayerSpecV1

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


class PreviewInputs(TypedDict):
    choices: dict[str, str]
    texts: dict[str, str]
    photo: str


def sample_text(spec: LayerSpecV1) -> str:
    """Sample customer text; never the field label itself (e.g. "Choose Quote")."""
    hint = f"{spec.role} {spec.label}".casefold()
    if "name" in hint:
        return "Emily"
    if "quote" in hint or "message" in hint or "saying" in hint:
        return "Made With Love"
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


def text_font(spec: LayerSpecV1, text: str) -> tuple[ImageFont.FreeTypeFont, int]:
    assert spec.box is not None and spec.font_id is not None
    for size in range(spec.box.h, 0, -1):
        font = ImageFont.truetype(str(font_path(spec.font_id)), size)
        bounds = font.getbbox(text, stroke_width=sum(s.width for s in spec.strokes))
        if bounds[2] - bounds[0] <= spec.box.w and bounds[3] - bounds[1] <= spec.box.h:
            return font, size
    raise ValueError("text does not fit")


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
            font, _ = text_font(spec, text)
            tile = Image.new("RGBA", (box.w, box.h))
            draw = ImageDraw.Draw(tile)
            stroke_width = sum(stroke.width for stroke in spec.strokes)
            bounds = font.getbbox(text, stroke_width=stroke_width)
            width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
            x = (
                0
                if spec.align == "left"
                else box.w - width
                if spec.align == "right"
                else (box.w - width) / 2
            )
            y = (box.h - height) / 2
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
            draw.text((x - bounds[0], y - bounds[1]), text, font=font, fill=spec.color)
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
