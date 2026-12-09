import json

import pytest

from app.crawlers.parsing.jsonld import select_product

URL = "https://pawfecthouse.com/products/main"
MAIN = {"@type": "Product", "url": "/products/main", "name": "Correct"}
RECOMMENDATION = {"@type": "Product", "url": "/products/recommended", "name": "Wrong"}


@pytest.mark.parametrize(
    "value", [MAIN, [RECOMMENDATION, MAIN], {"@graph": [RECOMMENDATION, MAIN]}]
)
def test_object_array_and_graph(value):
    selected, diagnostics = select_product([json.dumps(value)], [URL])
    assert selected.data["name"] == "Correct"
    assert not diagnostics


def test_multiple_blocks_and_invalid_json():
    selected, diagnostics = select_product(
        ["{bad", json.dumps(RECOMMENDATION), json.dumps(MAIN)], [URL]
    )
    assert selected.data["name"] == "Correct"
    assert selected.path == "json_ld[2]"
    assert diagnostics == ["invalid_json_ld: block 0"]


def test_unmatched_product_is_never_used():
    selected, diagnostics = select_product([json.dumps(RECOMMENDATION)], [URL])
    assert selected is None
    assert diagnostics[0].startswith("unmatched_json_ld")


def test_id_and_main_entity_identity():
    for identity in ({"@id": URL + "#product"}, {"mainEntityOfPage": {"@id": URL}}):
        selected, _ = select_product(
            [json.dumps({"@type": ["Thing", "Product"], **identity})], [URL]
        )
        assert selected is not None


def test_canonical_identity_has_priority_over_requested_alias():
    selected, _ = select_product(
        [json.dumps([RECOMMENDATION, MAIN])], [URL, "https://pawfecthouse.com/products/recommended"]
    )
    assert selected.data["name"] == "Correct"


def test_numeric_decimal_literals_preserve_precision():
    selected, _ = select_product(
        ['{"@type":"Product","url":"/products/main","offers":{"price":0.1234567890123456789}}'],
        [URL],
    )
    assert selected.data["offers"]["price"] == "0.1234567890123456789"
