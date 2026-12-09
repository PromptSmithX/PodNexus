from decimal import Decimal

from app.crawlers.parsing.specs import parse_specs


async def test_inconsistent_diameter_preserves_raw_and_warns(adapter):
    product = await adapter.extract_product(
        "https://pawfecthouse.com/products/best-friends-ceramic-ornament"
    )
    spec = product.physical_spec
    assert spec.material == "ceramic" and spec.shape == "circle" and spec.product_type == "ornament"
    assert spec.diameter_mm == Decimal("71.882")
    assert spec.thickness_mm == Decimal("3")
    assert [(s.value_raw, s.unit_raw, s.diameter_mm) for s in spec.size_variants] == [
        ("2.83", "in", Decimal("71.882")),
        ("72", "mm", Decimal("72")),
        ("7.5", "cm", Decimal("75")),
    ]
    assert spec.warnings[0].startswith("conflicting_diameter_measurements")
    assert spec.field_evidence["material"].observation == "observed"
    assert spec.field_evidence["diameter_mm"].observation == "inferred"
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
        Decimal("93.98"),
        Decimal("114.30"),
        Decimal("139.70"),
    ]
    assert product.physical_spec.width_mm is None
    assert all(s.diameter_mm is None for s in product.physical_spec.size_variants)
    assert [v.size for v in product.variants] == ["3.7 IN", "4.5 IN", "5.5 IN"]


def test_unlabelled_size_does_not_imply_diameter(document):
    spec = parse_specs(None, document(""), ["3.7 IN"])
    size = spec.size_variants[0]
    assert size.value_raw == "3.7" and size.unit_raw == "IN"
    assert size.width_mm is size.diameter_mm is size.height_mm is None
