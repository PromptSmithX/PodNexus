"""Conservative catalog mapping: missing units, safe areas and tolerances stay unknown."""

import re
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from app.schemas.enums import Material, ProductType, Shape
from app.suppliers.connectors.base import (
    PrintifyBlueprint,
    PrintifyProvider,
    PrintifyVariant,
    SizeGuide,
)

# Ordered: specific families first (a "Canvas Tote Bag" is a tote bag, "Swim Trunks" are not
# shorts, a "Hoodie" is not a tee). Matched on titles only; descriptions mention everything.
KEYWORDS: dict[str, tuple[str, ...]] = {
    "swim_trunks": ("swim trunk", "swim short", "board short", "swimwear", "swim brief"),
    "tote_bag": ("tote bag", "tote", "shopping bag", "canvas bag"),
    "toiletry_bag": (
        "toiletry bag",
        "cosmetic bag",
        "makeup bag",
        "travel pouch",
        "dopp kit",
        "accessory pouch",
        "pouch",
    ),
    "backpack": ("backpack", "drawstring bag"),
    "pet_accessory": (
        "pet bandana",
        "pet bed",
        "dog bandana",
        "pet collar",
        "pet tag",
        "pet bowl",
        "dog bowl",
        "pet hoodie",
        "pet tank",
    ),
    "pillow": ("pillow", "cushion"),
    "blanket": ("blanket", "throw"),
    "plush": ("plush", "stuffed animal", "stuffed toy", "plushie", "doll"),
    "hoodie": ("hoodie", "hooded sweatshirt", "zip hoodie"),
    "sweatshirt": ("sweatshirt", "crewneck", "pullover"),
    "tank_top": ("tank top", "tank"),
    "long_sleeve": ("long sleeve",),
    "t_shirt": ("t-shirt", "t shirt", "tee"),
    "shorts": ("shorts",),
    "socks": ("socks", "sock"),
    "hat": ("hat", "cap", "beanie", "bucket hat", "trucker"),
    "apron": ("apron",),
    "towel": ("towel",),
    "doormat": ("doormat", "door mat", "floor mat"),
    "mouse_pad": ("mouse pad", "mousepad", "desk mat"),
    "phone_case": ("phone case", "iphone case", "samsung case", "case for"),
    "tumbler": ("tumbler",),
    "water_bottle": ("water bottle", "bottle"),
    "mug": ("mug",),
    "ornament": ("ornament",),
    "plaque": ("plaque",),
    "puzzle": ("puzzle",),
    "notebook": ("notebook", "journal"),
    "sticker": ("sticker", "decal"),
    "keychain": ("keychain", "key chain", "keyring"),
    "jewelry": ("necklace", "bracelet", "earring", "pendant", "ring"),
    "poster": ("poster", "print"),
    "canvas": ("canvas",),
}


def classify_title(text: str | None) -> str | None:
    """Family of a product title (Printify blueprint or competitor listing)."""
    if not text:
        return None
    return next(
        (key for key, terms in KEYWORDS.items() if any(word(text, term) for term in terms)), None
    )


def word(text: str, value: str) -> bool:
    return bool(re.search(r"(?<!\w)" + re.escape(value) + r"s?(?!\w)", text.casefold()))


CUT_TO_DESIGN = re.compile(
    r"\b(custom[\s-]+shaped?|die[\s-]*cut|cut[\s-]+to[\s-]+shape|shaped\s+acrylic"
    r"|cut\s+(?:along|around)\s+(?:the\s+)?(?:design|outline))\b",
    re.I,
)


def cut_to_design(title: str | None, description: str | None) -> bool:
    """True when the blank is cut along the uploaded design's outline (no fixed shape)."""
    return bool(CUT_TO_DESIGN.search(f"{title or ''} {description or ''}"))


def product_type(blueprint: PrintifyBlueprint) -> str | None:
    return classify_title(blueprint.title)


def physical_size(variant: PrintifyVariant, guide: SizeGuide) -> tuple[dict[str, str], str | None]:
    size = variant.options.get("size", "")
    match = re.fullmatch(
        r'\s*(\d+(?:\.\d+)?)\s*("|in|inch|cm|mm)\s*[x×]\s*(\d+(?:\.\d+)?)\s*("|in|inch|cm|mm)\s*',
        size,
        re.I,
    )
    if match:
        factors = {
            '"': Decimal("25.4"),
            "in": Decimal("25.4"),
            "inch": Decimal("25.4"),
            "cm": Decimal(10),
            "mm": Decimal(1),
        }
        w, h = (
            Decimal(match[1]) * factors[match[2].lower()],
            Decimal(match[3]) * factors[match[4].lower()],
        )
        if w > 0 and h > 0:
            return {"width": str(w), "height": str(h)}, "variant.options.size"
    if size not in guide.sizes:
        return {}, None
    index = guide.sizes.index(size)
    dimensions: dict[str, str] = {}
    for measurement in guide.types:
        key = {"width": "width", "height": "height", "length": "height"}.get(
            measurement.name.casefold()
        )
        factor = {"in": Decimal("25.4"), "cm": Decimal(10), "mm": Decimal(1)}.get(measurement.units)
        if not key or factor is None or index >= len(measurement.ranges):
            continue
        interval = measurement.ranges[index]
        try:
            low, high = Decimal(interval.from_ or ""), Decimal(interval.to or "")
            if low.is_finite() and high.is_finite() and low == high and low > 0:
                dimensions[key] = str(low * factor)
        except InvalidOperation:
            continue
    return dimensions, "size_guide" if dimensions else None


def map_variant(
    supplier_id: UUID,
    blueprint: PrintifyBlueprint,
    provider: PrintifyProvider,
    variant: PrintifyVariant,
    guide: SizeGuide,
    market: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    from app.suppliers.importer import normalize

    family = product_type(blueprint)
    # The frozen importer only accepts the current ProductType enum. Unsupported families
    # are indexed, but never relabeled as another product family.
    if family not in {p.value for p in ProductType} - {"unknown"}:
        raise ValueError("unsupported_product_type")
    text = f"{blueprint.title} {blueprint.description or ''}"
    material = next(
        (m.value for m in Material if m != Material.UNKNOWN and word(text, m.value)), None
    )
    option_text = " ".join(variant.options.values())
    shape = next(
        (
            s.value
            for s in Shape
            if s not in {Shape.UNKNOWN, Shape.CUSTOM} and word(option_text, s.value)
        ),
        None,
    )
    if shape is None:
        shape = "circle" if word(option_text, "round") else None
    # A blank cut along the design's own outline (die-cut acrylic, shaped wood...) has no
    # fixed shape: the print file's transparent area defines the cut.
    cut_to_shape = cut_to_design(blueprint.title, blueprint.description)
    if cut_to_shape:
        shape = Shape.CUSTOM.value
    dimensions, provenance = physical_size(variant, guide)
    placeholders = {p.position: p for p in variant.placeholders}
    if len(placeholders) != len(variant.placeholders):
        raise ValueError("duplicate_placeholder_position")
    # The official Printify API gives exact print-area pixel sizes; print files are
    # specified in pixels, so positive px for every placeholder is the production spec.
    # Physical mm/DPI is optional extra evidence, never invented.
    pixels_ok = bool(placeholders) and all(
        p.width > 0 and p.height > 0 for p in placeholders.values()
    )
    geometry_status = (
        "verified" if pixels_ok else ("partial" if placeholders or dimensions else "unknown")
    )
    dpis: dict[str, dict[str, float]] = {}
    if placeholders and shape and dimensions.get("width") and dimensions.get("height"):
        for position, p in placeholders.items():
            x = p.width / (float(dimensions["width"]) / 25.4)
            y = p.height / (float(dimensions["height"]) / 25.4)
            if abs(x - y) / max(x, y) <= 0.01:
                dpis[position] = {"x": x, "y": y}
    methods = {p.decoration_method for p in placeholders.values() if p.decoration_method}
    row = normalize(
        {
            "sku": f"bp{blueprint.id}-pp{provider.id}",
            "variant_key": f"v{variant.id}",
            "product_type": family,
            "material": material,
            "shape": shape,
            "shape_mode": "custom" if cut_to_shape else "fixed" if shape else "unknown",
            "dimensions_mm": dimensions,
            "print": {
                "technology": next(iter(methods)) if len(methods) == 1 else None,
                "sides": len(placeholders) or None,
                "regions": [
                    {
                        "key": p.position,
                        "template_id": None,
                        "required_dpi": None,
                        "bleed_mm": None,
                        "safe_mask_ref": None,
                        "exclusion_mask_ref": None,
                        "allowed_formats": ["png"],
                    }
                    for p in placeholders.values()
                ],
            },
            "market": market,
            "unit_cost": None,
            "currency": None,
            "shipping_cost": None,
            "lead_time_days": None,
            "availability": "unknown"
            if variant.is_available is None
            else "available"
            if variant.is_available
            else "unavailable",
            # Owner decision: blanks from the official Printify API are approved on sync.
            "approval_status": "approved",
            "source_evidence_refs": [
                f"printify:blueprint:{blueprint.id}:provider:{provider.id}:variant:{variant.id}"
            ],
            "templates": [
                {
                    "region_key": p.position,
                    # Official API pixel placeholders are the authoritative print area.
                    "status": "verified" if pixels_ok else "unverified",
                    "source_ref": f"printify:placeholder:{p.position}",
                    "geometry": {
                        "coordinate_system": "normalized_0_1",
                        "canvas_w": p.width,
                        "canvas_h": p.height,
                        # Printify gives no separate safe region: use the full print area.
                        "safe": [{"rect": [0.0, 0.0, 1.0, 1.0]}] if pixels_ok else [],
                        "bleed": [],
                        "exclusion": [],
                        "side": "back" if p.position == "back" else "front",
                    },
                }
                for p in placeholders.values()
            ],
        },
        supplier_id,
    )
    evidence = {
        "external_ids": {
            "connector": "printify",
            "blueprint_id": blueprint.id,
            "print_provider_id": provider.id,
            "variant_id": variant.id,
        },
        "geometry_status": geometry_status,
        "physical_provenance": provenance,
        "dpi": dpis,
        "safe_region_source": "full_print_area" if pixels_ok else "none",
        "physical_size": "derived" if dimensions else "not_provided",
        "blueprint": blueprint.model_dump(mode="json"),
        "provider": provider.model_dump(mode="json"),
        "variant": variant.model_dump(mode="json"),
        "size_guide": guide.model_dump(mode="json", by_alias=True),
    }
    return row.model_dump(mode="json"), evidence
