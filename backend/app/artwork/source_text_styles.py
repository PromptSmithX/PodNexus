"""How the market product styles its own personalised text, read from its design data.

Personalisation apps (Teeinblue today) publish each text layer's design settings in the
campaign JSON the crawler already stored: font, outline, tilt, arc and letter spacing.
These numbers are style references for Gemini's text placement only; no asset, word or
URL of the market product ever reaches our art or its provenance. Products without such
data return no styles and placement relies on the product photos alone.
"""

import json
import math
import re
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import RawDocument, SourceEvidence
from app.storage import ObjectStore

if TYPE_CHECKING:
    from app.artwork.contracts import LayerSpecV1

CAMPAIGN_URL_PART = "teeinblue.com/api/merchant/campaigns/"
TEXT_TYPES = {"text", "curve-text"}
MAX_STYLES = 8
CAP_HEIGHT = 0.7  # capital height as a share of the font size


def _size(layer: dict[str, Any]) -> float:
    custom = layer.get("custom_font") if layer.get("typography_type") == "custom" else None
    for source in (custom, layer.get("typography")):
        if isinstance(source, dict):
            try:
                size = float(source.get("size") or 0)
            except (TypeError, ValueError):
                continue
            if size > 0:
                return size
    return 0.0


def _font_family(layer: dict[str, Any]) -> str:
    for key in ("custom_font", "typography"):
        source = layer.get(key)
        if isinstance(source, dict) and source.get("family"):
            if key == "typography" and layer.get("typography_type") == "custom":
                continue
            return str(source["family"])[:60]
    return ""


def _number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def text_styles_from_campaign(campaign: Any) -> list[dict[str, Any]]:
    """One style entry per original text layer (copies that mirror another layer skipped)."""
    styles: list[dict[str, Any]] = []
    seen: set[str] = set()

    def visit(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                visit(item)
            return
        if not isinstance(node, dict):
            return
        if (
            node.get("type") in TEXT_TYPES
            and not node.get("retrieval_layer")
            and node.get("visible", True) is not False
        ):
            label = str(node.get("form_label") or node.get("raw_label") or node.get("name") or "")
            size = _size(node)
            # "Enter Name #2" repeats "Enter Name #1" for another person: one style each.
            key = re.sub(r"\s*#\d+\s*$", "", label).casefold()
            if label and size > 0 and key not in seen and len(styles) < MAX_STYLES:
                seen.add(key)
                stroke = _number(node.get("stroke_width")) if node.get("stroke_enabled") else 0.0
                width = _number(node.get("width"))
                radius = _number(node.get("curve_radius"))
                curve = 0.0
                if node.get("type") == "curve-text" and radius > 0 and width > 0:
                    # Arc angle the text spans, as a share of a quarter circle.
                    curve = min(1.0, (width / radius) / (math.pi / 2))
                styles.append(
                    {
                        "field_label": label[:80],
                        "font_family": _font_family(node),
                        "fill_color": str(node.get("color") or "")[:32],
                        "stroke_color": str(node.get("stroke_color") or "")[:32] if stroke else "",
                        # Design apps centre the stroke on the letter edge (half shows)
                        # and size it by the font size; ours grows outward and is a share
                        # of the capital height (about 0.7 of the font size).
                        "stroke_ratio": round(stroke / 2 / (size * CAP_HEIGHT), 3),
                        # Design apps turn clockwise; our layers counter-clockwise.
                        "rotation": round(-_number(node.get("rotate")), 1) + 0.0,
                        "arc_bend": round(curve, 2),
                        # Fabric-style spacing is in thousandths of the font size.
                        "letter_spacing_to_font_size": round(
                            _number(node.get("letter_spacing")) / 1000, 3
                        ),
                        "align": str(node.get("align") or "")[:10],
                    }
                )
        for value in node.values():
            if isinstance(value, (dict, list)):
                visit(value)

    if isinstance(campaign, dict):
        visit(campaign.get("artworks") or [])
    return styles


_FONT_KEYWORDS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("great vibes", "vibes", "edwardian", "calligraph", "copperplate script", "snell"),
        "great-vibes-regular",
    ),
    (("dancing script", "dancing"), "dancing-script-regular"),
    (("alex brush",), "alex-brush"),
    (("allura",), "allura"),
    (("sacramento",), "sacramento"),
    (("parisienne",), "parisienne"),
    (("pacifico",), "pacifico"),
    (("lobster",), "lobster"),
    (("yellowtail",), "yellowtail"),
    (("satisfy",), "satisfy"),
    (("courgette",), "courgette"),
    (("cookie",), "cookie"),
    (("kaushan",), "kaushan-script"),
    (("berkshire",), "berkshire-swash"),
    (("script", "cursive", "brush", "handwriting"), "dancing-script-regular"),
    (("caveat", "marker", "chalk", "hand", "amatic", "patrick", "gochi"), "caveat-brush"),
    (("christmas", "holiday", "festive", "santa", "snow"), "mountains-of-christmas-bold"),
    (
        (
            "fredoka",
            "baloo",
            "chewy",
            "sniglet",
            "lilita",
            "luckiest",
            "comic",
            "rounded",
            "bubble",
            "cooper",
        ),
        "fredoka-bold",
    ),
    (("varsity", "collegiate", "athletic", "jersey", "graduate"), "graduate-regular"),
    (("stencil", "saira", "black ops"), "saira-stencil-one"),
    (("slab", "alfa", "rockwell", "clarendon", "courier", "typewriter"), "alfa-slab-one-regular"),
    (("cinzel", "trajan", "engraved"), "cinzel-regular"),
    (("playfair", "bodoni", "didot"), "playfair-display-regular"),
    (
        ("baskerville", "times", "georgia", "garamond", "palatino", "serif"),
        "libre-baskerville-bold",
    ),
    (("bebas",), "bebas-neue-regular"),
    (("anton", "impact", "condensed"), "anton-regular"),
    (("oswald",), "oswald-regular"),
    (("bungee",), "bungee-regular"),
    (
        (
            "geist",
            "arial",
            "helvetica",
            "montserrat",
            "poppins",
            "roboto",
            "inter",
            "open sans",
            "lato",
            "sans",
        ),
        "geist-regular",
    ),
)


def map_source_font(font_family: str) -> str | None:
    """Map a crawled font family name to the closest approved font_id."""
    from app.artwork.fonts_registry import APPROVED_FONTS

    cleaned = re.sub(r"[^a-z0-9]+", " ", font_family.casefold()).strip()
    if not cleaned:
        return None
    for font_id, entry in APPROVED_FONTS.items():
        fam = re.sub(r"[^a-z0-9]+", " ", str(entry.get("family", "")).casefold()).strip()
        if cleaned == fam or cleaned == font_id.replace("-", " "):
            return font_id
    for tokens, font_id in _FONT_KEYWORDS:
        if any(tok in cleaned for tok in tokens) and font_id in APPROVED_FONTS:
            return font_id
    return "geist-regular"


def _hex_or_none(value: Any) -> str | None:
    raw = str(value or "").strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", raw):
        return raw.lower()
    if re.fullmatch(r"#[0-9a-fA-F]{3}", raw):
        return ("#" + "".join(c * 2 for c in raw[1:])).lower()
    return None


def match_source_style(layer: Any, styles: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Pick the source text style entry that best matches `layer`."""
    if not styles:
        return None
    if len(styles) == 1:
        return styles[0]
    hint = f"{getattr(layer, 'source_field', '') or ''} {getattr(layer, 'label', '')} {getattr(layer, 'role', '')} {getattr(layer, 'id', '')}".casefold()
    hint_tokens = set(re.findall(r"[a-z]+", hint))
    best: dict[str, Any] | None = None
    best_score = -1
    for style in styles:
        label = str(style.get("field_label") or "").casefold()
        tokens = set(re.findall(r"[a-z]+", label))
        score = len(hint_tokens & tokens)
        if score > best_score:
            best_score = score
            best = style
    return best if best_score > 0 else styles[0]


def apply_source_style(layer: "LayerSpecV1", style: dict[str, Any]) -> "LayerSpecV1":
    """Apply source product text style onto a LayerSpecV1 (source font & strokes win)."""
    from app.artwork.contracts import LayerSpecV1, TextStrokeV1

    update: dict[str, Any] = {}
    mapped_font = map_source_font(str(style.get("font_family") or ""))
    if mapped_font:
        update["font_id"] = mapped_font
    fill = _hex_or_none(style.get("fill_color"))
    if fill:
        update["color"] = fill
    stroke_hex = _hex_or_none(style.get("stroke_color"))
    stroke_ratio = _number(style.get("stroke_ratio"))
    if stroke_hex and stroke_ratio > 0:
        box = getattr(layer, "box", None)
        letter_px = float(getattr(layer, "max_font_px", None) or (box.h * 0.6 if box else 40))
        px = max(1, min(64, round(min(stroke_ratio, 0.4) * letter_px)))
        update["strokes"] = [TextStrokeV1(color=stroke_hex, width=px)]
    rot = _number(style.get("rotation"))
    if abs(rot) >= 1.0:
        update["rotation"] = round(max(-45.0, min(45.0, rot)), 1)
    arc = _number(style.get("arc_bend"))
    if abs(arc) >= 0.05 and getattr(layer, "warp", None) is None:
        update["curve"] = round(max(-1.0, min(1.0, arc)), 2)
    spacing = _number(style.get("letter_spacing_to_font_size"))
    if spacing >= 0.01:
        update["letter_spacing"] = round(min(0.5, spacing), 3)
    align = str(style.get("align") or "")
    if align in {"left", "center", "right"}:
        update["align"] = align
    if not update:
        return layer
    return LayerSpecV1.model_validate({**layer.model_dump(), **update})


def product_text_styles(
    session: Session, store: ObjectStore, product_id: UUID
) -> list[dict[str, Any]]:
    """The stored campaign's text styles for a market product; empty when unknown."""
    urls = session.scalars(
        select(SourceEvidence.url)
        .where(
            SourceEvidence.product_id == product_id,
            SourceEvidence.url.contains(CAMPAIGN_URL_PART),
        )
        .order_by(SourceEvidence.captured_at.desc())
        .limit(3)
    ).all()
    for url in dict.fromkeys(urls):
        document = session.scalar(
            select(RawDocument)
            .where(RawDocument.url == url)
            .order_by(RawDocument.captured_at.desc())
            .limit(1)
        )
        if document is None:
            continue
        try:
            styles = text_styles_from_campaign(json.loads(store.get(document.storage_key)))
        except (OSError, ValueError, KeyError):
            continue
        if styles:
            return styles
    return []
