import re
from decimal import ROUND_HALF_UP, Decimal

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
DIM_2D = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*[x×]\s*(\d+(?:[.,]\d+)?)\s*(mm|cm|inches|inch|in|\")(?![a-z])",
    re.I,
)
UNIT_PRIORITY = {"mm": 0, "cm": 1, "in": 2, "inch": 2, "inches": 2}


def millimeters(value: str, unit: str) -> Decimal:
    converted = Decimal(value.replace(",", ".")) * UNIT_MM[unit]
    return (
        converted.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        if UNIT_PRIORITY[unit] == 2
        else converted
    )


def parse_specs(
    text: str | None,
    document: Document,
    size_labels: list[str] | None = None,
    *,
    source_locator: str = "description/specification rules",
    source_method: EvidenceMethod = EvidenceMethod.HTML,
    extra_text: str | None = None,
    product_type_hints: list[str | None] | None = None,
) -> PhysicalSpec:
    spec = PhysicalSpec(description_raw=text, specification_raw=text)
    if not text and not size_labels:
        return spec
    source = text or ""

    def record(field: str, raw: JsonValue, inferred: bool = False, derived: bool = False) -> None:
        evidence_id = document.add_evidence(
            f"physical_spec.{field}",
            raw,
            source_locator,
            EvidenceMethod.DERIVED_RULE if inferred or derived else source_method,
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
            {
                "ceramic": "ceramic",
                "acrylic": "acrylic",
                "wood": "wood",
                "fabric": "fabric",
                "fleece": "fabric",
                "sherpa": "fabric",
            },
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
        match = re.search(rf"\b{label}\s*:\s*\n?\s*([^;\n.]+)", source, re.I)
        if not match:
            continue
        raw = match.group(1).strip()
        lower = raw.lower()
        normalized = vocabulary.get(lower)
        if normalized is None:
            normalized = next(
                (
                    val
                    for key, val in vocabulary.items()
                    if re.search(rf"\b{re.escape(key)}\b", lower)
                ),
                "unknown",
            )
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

    if spec.product_type is None and product_type_hints:
        pt_vocab = vocabularies[0][1]
        for hint in product_type_hints:
            if not hint:
                continue
            hint_lower = hint.lower()
            matched_pt = next(
                (
                    val
                    for key, val in pt_vocab.items()
                    if re.search(rf"\b{re.escape(key)}\b", hint_lower)
                ),
                None,
            )
            if matched_pt:
                spec.product_type = ProductType(matched_pt)
                record("product_type", hint.strip(), inferred=True)
                break

    if spec.shape is None:
        shape_source = f"{source}\n{extra_text or ''}"
        shape_match = re.search(
            r"\b(?<!than\s)(?<!traditional\s)(round|circle)\s+(?:ceramic|acrylic|wood|ornament|plaque)\b",
            shape_source,
            re.I,
        )
        if shape_match:
            spec.shape = Shape.CIRCLE
            spec.shape_mode = "fixed"
            record("shape", shape_match.group(1), inferred=True)
            record("shape_mode", shape_match.group(1), inferred=True)

    if spec.material is None:
        mat_match = re.search(
            r"\b(?:made\s+(?:of|from)|material\s+options?[^.\n]*?)\b(ceramic|acrylic|wood|fabric|fleece|sherpa)\b",
            source,
            re.I,
        ) or re.search(r"\b(fleece|sherpa)\b", source, re.I)
        if mat_match:
            token = mat_match.group(1).lower()
            spec.material = Material("fabric" if token in {"fleece", "sherpa"} else token)
            record("material", mat_match.group(0).strip())

    for field in ("width", "height", "diameter", "thickness"):
        match = re.search(rf"\b{field}\s*:\s*\n?\s*([^;\n]+)", source, re.I)
        measure_line = match.group(1) if match else None
        if measure_line is None and field == "diameter" and spec.shape == Shape.CIRCLE:
            size_match = re.search(r"\bSize\s*:\s*\n?\s*([^\n]+)", source, re.I)
            if size_match:
                cleaned_line = re.sub(
                    r"Please allow[^\n]*differences?[^\n]*",
                    "",
                    size_match.group(1),
                    flags=re.I,
                ).strip()
                if cleaned_line:
                    measure_line = cleaned_line
        if not measure_line:
            continue
        measurements = list(MEASUREMENT.finditer(measure_line))
        exact_values: list[Decimal] = []
        choices: list[tuple[int, Decimal, str, str]] = []
        raw_values: list[JsonValue] = []
        for item in measurements:
            value, unit = item.group(1), item.group(2)
            unit_key = "in" if unit == '"' else unit.lower()
            mm = millimeters(value, unit_key)
            exact_values.append(Decimal(value.replace(",", ".")) * UNIT_MM[unit_key])
            choices.append((UNIT_PRIORITY[unit_key], mm, unit_key, value))
            raw_values.append({"value": value, "unit": unit})
            # Preserve every displayed measurement, including inconsistent conversions.
            if field == "diameter":
                index = len(spec.size_variants)
                evidence_id = document.add_evidence(
                    f"physical_spec.size_variants[{index}].diameter_mm",
                    item.group(),
                    source_locator,
                    EvidenceMethod.DERIVED_RULE,
                )
                spec.field_evidence[f"size_variants[{index}].diameter_mm"] = FieldEvidence(
                    evidence_ids=[evidence_id],
                    observation="observed",
                    raw_value={"value": value, "unit": unit},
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
        if choices:
            _, normalized_mm, preferred_unit, preferred_raw = min(choices, key=lambda item: item[0])
            if field == "diameter":
                spec.diameter_mm = normalized_mm
            elif field == "width":
                spec.width_mm = normalized_mm
            elif field == "height":
                spec.height_mm = normalized_mm
            else:
                spec.thickness_mm = normalized_mm
            record(f"{field}_mm", raw_values, derived=True)
            if len(set(exact_values)) > 1:
                basis = (
                    f"preferred native mm value {preferred_raw}"
                    if preferred_unit == "mm"
                    else f"preferred {preferred_unit} value {preferred_raw} ({normalized_mm} mm)"
                )
                spec.warnings.append(
                    f"conflicting_{field}_measurements: exact converted mm values {', '.join(map(str, exact_values))}; {basis}"
                )

    unique_labels = list(
        dict.fromkeys(label.strip() for label in (size_labels or []) if label and label.strip())
    )
    for label in unique_labels:
        match_2d = DIM_2D.search(label)
        if match_2d:
            w_raw, h_raw, unit = match_2d.group(1), match_2d.group(2), match_2d.group(3)
            unit_key = "in" if unit == '"' else unit.lower()
            w_mm = millimeters(w_raw, unit_key)
            h_mm = millimeters(h_raw, unit_key)
            index = len(spec.size_variants)
            raw_size_2d: JsonValue = {
                "label": label,
                "width": w_raw,
                "height": h_raw,
                "unit": unit,
            }
            evidence_id = document.add_evidence(
                f"physical_spec.size_variants[{index}].dimensions_mm",
                raw_size_2d,
                "description and [data-variant] [data-size]",
                EvidenceMethod.DERIVED_RULE,
            )
            spec.field_evidence[f"size_variants[{index}].dimensions_mm"] = FieldEvidence(
                evidence_ids=[evidence_id],
                observation="observed",
                raw_value=raw_size_2d,
            )
            spec.size_variants.append(
                SizeVariant(
                    label_raw=label,
                    unit_raw=unit,
                    value_raw=f"{w_raw}x{h_raw}",
                    width_mm=w_mm,
                    height_mm=h_mm,
                    evidence_ids=[evidence_id],
                )
            )
            continue

        match = MEASUREMENT.search(label)
        if not match:
            continue
        value, unit = match.group(1), match.group(2)
        index = len(spec.size_variants)
        dimension = re.search(r"Size dimension\s*:\s*(width|height|diameter)\b", source, re.I)
        inferred_diameter = dimension is None and spec.shape == Shape.CIRCLE
        field = (
            f"size_variants[{index}].{dimension.group(1).lower()}_mm"
            if dimension
            else f"size_variants[{index}].diameter_mm"
            if inferred_diameter
            else f"size_variants[{index}].label_raw"
        )
        raw_size: JsonValue = {
            "label": label,
            "value": value,
            "unit": unit,
            "dimension": dimension.group() if dimension else None,
        }
        evidence_id = document.add_evidence(
            f"physical_spec.{field}",
            raw_size,
            "description and [data-variant] [data-size]",
            EvidenceMethod.DERIVED_RULE,
        )
        spec.field_evidence[field] = FieldEvidence(
            evidence_ids=[evidence_id],
            observation="inferred" if (dimension or inferred_diameter) else "observed",
            raw_value=raw_size,
        )
        mm = millimeters(value, "in" if unit == '"' else unit.lower())
        # A size label alone does not identify width, height or diameter unless shape is round.
        spec.size_variants.append(
            SizeVariant(
                label_raw=label,
                unit_raw=unit,
                value_raw=value,
                width_mm=mm if dimension and dimension.group(1).lower() == "width" else None,
                height_mm=mm if dimension and dimension.group(1).lower() == "height" else None,
                diameter_mm=mm
                if (dimension and dimension.group(1).lower() == "diameter") or inferred_diameter
                else None,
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
