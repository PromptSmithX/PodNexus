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
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import RawDocument, SourceEvidence
from app.storage import ObjectStore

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
