from decimal import Decimal

import pytest

from app.crawlers.parsing.specs import parse_specs


async def test_inconsistent_diameter_preserves_raw_and_warns(adapter):
    product = await adapter.extract_product(
        "https://pawfecthouse.com/products/best-friends-ceramic-ornament"
    )
    spec = product.physical_spec
    assert spec.material == "ceramic" and spec.shape == "circle" and spec.product_type == "ornament"
    assert spec.diameter_mm == Decimal("72")
    assert spec.thickness_mm == Decimal("3")
    assert [(s.value_raw, s.unit_raw, s.diameter_mm) for s in spec.size_variants] == [
        ("2.83", "in", Decimal("71.9")),
        ("72", "mm", Decimal("72")),
        ("7.5", "cm", Decimal("75")),
    ]
    assert spec.warnings[0].startswith("conflicting_diameter_measurements")
    assert "preferred native mm value 72" in spec.warnings[0]
    assert spec.field_evidence["material"].observation == "observed"
    assert spec.field_evidence["diameter_mm"].observation == "observed"
    assert spec.field_evidence["diameter_mm"].raw_value == [
        {"value": "2.83", "unit": "in"},
        {"value": "72", "unit": "mm"},
        {"value": "7.5", "unit": "cm"},
    ]
    assert spec.field_evidence["thickness_mm"].observation == "observed"
    assert spec.field_evidence["thickness_mm"].raw_value == [{"value": "3", "unit": "mm"}]
    assert spec.field_evidence["shape"].observation == "observed"
    assert spec.field_evidence["shape_mode"].observation == "inferred"
    for index, size in enumerate(spec.size_variants):
        evidence = spec.field_evidence[f"size_variants[{index}].diameter_mm"]
        assert evidence.observation == "observed"
        assert evidence.raw_value == {"value": size.value_raw, "unit": size.unit_raw}
        assert evidence.evidence_ids == size.evidence_ids
    assert spec.print_technology == "UV printing"
    assert spec.print_sides == 1 and spec.has_hanging_hole is True
    assert "printable_area" not in spec.model_dump()


def test_unknown_vs_absent_and_3d_wording(document):
    spec = parse_specs("Artwork has a 3D effect.", document(""))
    assert spec.material is None and spec.shape is None and spec.is_faux_3d is None
    spec = parse_specs("Material: Glass; Shape: Hexagon; Product type: Bowl;", document(""))
    assert spec.material == spec.shape == spec.product_type == "unknown"
    assert spec.field_evidence["material"].raw_value == "Glass"
    assert parse_specs("Printed 3D illusion", document("")).is_faux_3d is True
    empty = parse_specs(None, document(""))
    assert empty.width_mm is None and empty.material is None and empty.field_evidence == {}


async def test_variant_sizes_have_evidenced_dimension_only(adapter):
    product = await adapter.extract_product(
        "https://pawfecthouse.com/products/family-with-pets-2026"
    )
    assert product.physical_spec.material == "acrylic"
    assert product.physical_spec.is_faux_3d is None
    assert [s.width_mm for s in product.physical_spec.size_variants] == [
        Decimal("94.0"),
        Decimal("114.3"),
        Decimal("139.7"),
    ]
    assert product.physical_spec.width_mm is None
    assert all(s.diameter_mm is None for s in product.physical_spec.size_variants)
    assert [v.size for v in product.variants] == ["3.7 IN", "4.5 IN", "5.5 IN"]
    for index, size in enumerate(product.physical_spec.size_variants):
        evidence = product.physical_spec.field_evidence[f"size_variants[{index}].width_mm"]
        assert evidence.observation == "inferred"
        assert evidence.raw_value == {
            "label": size.label_raw,
            "value": size.value_raw,
            "unit": size.unit_raw,
            "dimension": "Size dimension: Width",
        }
        assert evidence.evidence_ids == size.evidence_ids


def test_unlabelled_size_does_not_imply_diameter(document):
    spec = parse_specs(None, document(""), ["3.7 IN"])
    size = spec.size_variants[0]
    assert size.value_raw == "3.7" and size.unit_raw == "IN"
    assert size.width_mm is size.diameter_mm is size.height_mm is None
    assert spec.field_evidence["size_variants[0].label_raw"].observation == "observed"


@pytest.mark.parametrize(
    ("measurements", "expected", "basis"),
    [
        ("2.83 in / 7.5 cm / 72 mm", "72", "preferred native mm value 72"),
        ("72 mm / 2.83 in / 7.5 cm", "72", "preferred native mm value 72"),
        ("2.83 in / 7.5 cm", "75.0", "preferred cm value 7.5"),
        ("7.5 cm / 2.83 in", "75.0", "preferred cm value 7.5"),
    ],
)
def test_dimension_unit_priority_is_independent_of_display_order(
    document, measurements, expected, basis
):
    spec = parse_specs(f"Diameter: {measurements};", document(""))
    assert spec.diameter_mm == Decimal(expected)
    assert basis in spec.warnings[0]
    assert spec.field_evidence["diameter_mm"].observation == "observed"
    assert len(spec.field_evidence["diameter_mm"].raw_value) == len(spec.size_variants)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("2.83 in", "71.9"), ("0.25 inch", "6.4"), ("3.125 mm", "3.125"), ("7.23 cm", "72.30")],
)
def test_direct_dimensions_remain_observed_and_use_sensible_precision(document, raw, expected):
    spec = parse_specs(f"Thickness: {raw};", document(""))
    assert spec.thickness_mm == Decimal(expected)
    assert spec.field_evidence["thickness_mm"].observation == "observed"
    assert spec.warnings == []
