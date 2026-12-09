import re
from decimal import Decimal

from pydantic import JsonValue

from app.crawlers.parsing.document import Document
from app.schemas.enums import EvidenceMethod, Material, ProductType, Shape
from app.schemas.extraction import FieldEvidence, PhysicalSpec, SizeVariant

UNIT_MM = {
    "mm": Decimal("1"),
    "cm": Decimal("10"),
    "in": Decimal("25.4"),
    "inch": Decimal("25.4"),
    "inches": Decimal("25.4"),
}
MEASUREMENT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(mm|cm|inches|inch|in|\")(?![a-z])", re.I)


def parse_specs(
    text: str | None,
    document: Document,
    size_labels: list[str] | None = None,
    *,
    source_locator: str = "description/specification rules",
    source_method: EvidenceMethod = EvidenceMethod.HTML,
) -> PhysicalSpec:
    spec = PhysicalSpec(description_raw=text, specification_raw=text)
    if not text and not size_labels:
        return spec
    source = text or ""

    def record(field: str, raw: JsonValue, inferred: bool = False) -> None:
        evidence_id = document.add_evidence(
            f"physical_spec.{field}",
            raw,
            source_locator,
            EvidenceMethod.DERIVED_RULE if inferred else source_method,
        )
        spec.field_evidence[field] = FieldEvidence(
            evidence_ids=[evidence_id],
            observation="inferred" if inferred else "observed",
            raw_value=raw,
        )

    vocabularies: list[tuple[str, dict[str, str]]] = [
        (
            "product_type",
            {
                "ornament": "ornament",
                "mug": "mug",
                "plaque": "plaque",
                "blanket": "blanket",
                "t-shirt": "t_shirt",
            },
        ),
        (
            "material",
            {"ceramic": "ceramic", "acrylic": "acrylic", "wood": "wood", "fabric": "fabric"},
        ),
        (
            "shape",
            {
                "round": "circle",
                "circle": "circle",
                "rectangle": "rectangle",
                "heart": "heart",
                "custom": "custom",
            },
        ),
    ]
    for field, vocabulary in vocabularies:
        label = "Product type" if field == "product_type" else field
        match = re.search(rf"\b{label}\s*:\s*([^;\n.]+)", source, re.I)
        if not match:
            continue
        raw = match.group(1).strip()
        normalized = vocabulary.get(raw.lower(), "unknown")
        if field == "product_type":
            spec.product_type = ProductType(normalized)
        elif field == "material":
            spec.material = Material(normalized)
        else:
            spec.shape = Shape(normalized)
            spec.shape_mode = (
                "custom"
                if normalized == "custom"
                else "unknown"
                if normalized == "unknown"
                else "fixed"
            )
            record("shape_mode", raw, inferred=True)
        record(field, raw)

    for field in ("width", "height", "diameter", "thickness"):
        match = re.search(rf"\b{field}\s*:\s*([^;\n]+)", source, re.I)
        if not match:
            continue
        measurements = list(MEASUREMENT.finditer(match.group(1)))
        normalized_values: list[Decimal] = []
        raw_values: list[JsonValue] = []
        for item in measurements:
            value, unit = item.group(1), item.group(2)
            unit_key = "in" if unit == '"' else unit.lower()
            mm = Decimal(value.replace(",", ".")) * UNIT_MM[unit_key]
            normalized_values.append(mm)
            raw_values.append({"value": value, "unit": unit})
            # Preserve every displayed measurement, including inconsistent conversions.
            if field == "diameter":
                index = len(spec.size_variants)
                evidence_id = document.add_evidence(
                    f"physical_spec.size_variants[{index}]",
                    item.group(),
                    source_locator,
                    EvidenceMethod.DERIVED_RULE,
                )
                spec.size_variants.append(
                    SizeVariant(
                        label_raw=item.group(),
                        unit_raw=unit,
                        value_raw=value,
                        diameter_mm=mm,
                        evidence_ids=[evidence_id],
                    )
                )
        if normalized_values:
            normalized_mm = normalized_values[0]
            if field == "diameter":
                spec.diameter_mm = normalized_mm
            elif field == "width":
                spec.width_mm = normalized_mm
            elif field == "height":
                spec.height_mm = normalized_mm
            else:
                spec.thickness_mm = normalized_mm
            record(f"{field}_mm", raw_values, inferred=True)
            if len(set(normalized_values)) > 1:
                spec.warnings.append(
                    f"conflicting_{field}_measurements: normalized mm values {', '.join(map(str, normalized_values))}; first displayed value retained"
                )

    for label in size_labels or []:
        match = MEASUREMENT.search(label)
        if not match:
            continue
        value, unit = match.group(1), match.group(2)
        index = len(spec.size_variants)
        dimension = re.search(r"Size dimension\s*:\s*(width|height|diameter)\b", source, re.I)
        evidence_id = document.add_evidence(
            f"physical_spec.size_variants[{index}]",
            {"label": label, "dimension": dimension.group() if dimension else None},
            "description and [data-variant] [data-size]",
            EvidenceMethod.DERIVED_RULE,
        )
        mm = Decimal(value.replace(",", ".")) * UNIT_MM["in" if unit == '"' else unit.lower()]
        # A size label alone does not identify width, height or diameter.
        spec.size_variants.append(
            SizeVariant(
                label_raw=label,
                unit_raw=unit,
                value_raw=value,
                width_mm=mm if dimension and dimension.group(1).lower() == "width" else None,
                height_mm=mm if dimension and dimension.group(1).lower() == "height" else None,
                diameter_mm=mm if dimension and dimension.group(1).lower() == "diameter" else None,
                evidence_ids=[evidence_id],
            )
        )

    technology = re.search(r"Print technology\s*:\s*([^;\n.]+)", source, re.I)
    if technology:
        spec.print_technology = technology.group(1).strip()
        record("print_technology", spec.print_technology)
    sides = re.search(r"Print sides\s*:\s*([12])\b", source, re.I)
    if sides:
        spec.print_sides = int(sides.group(1))
        record("print_sides", sides.group())
    hole = re.search(r"Hanging hole\s*:\s*(yes|no)\b", source, re.I)
    if hole:
        spec.has_hanging_hole = hole.group(1).lower() == "yes"
        record("has_hanging_hole", hole.group())
    faux = re.search(r"\bfaux[ -]3d\b|\bprinted 3d illusion\b", source, re.I)
    if faux:
        spec.is_faux_3d = True
        record("is_faux_3d", faux.group())
    return spec
