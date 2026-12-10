"""Spec examples are SYNTHETIC fixtures; UUIDs are filled as server context would."""

import json
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.schemas.creative import ProductIdeaSpecV1, VisibleWhenV1
from app.schemas.intelligence import AnalysisInputManifestV1, ProductAnalysisV1
from app.schemas.suppliers import BlankRevisionV1
from app.schemas.workflow import DevelopmentRunCreate

SPEC = Path(__file__).with_name("spec_examples.json")


def spec_examples():
    return json.loads(SPEC.read_text(encoding="utf-8"))["examples"]


@pytest.mark.parametrize(
    "model,key",
    [
        (ProductAnalysisV1, "physical_hypotheses"),
        (BlankRevisionV1, "supplier_id"),
        (ProductIdeaSpecV1, "title_en"),
        (DevelopmentRunCreate, "target_ideas"),
    ],
)
def test_roundtrip_spec_examples_and_extra_forbidden(model, key):
    example = next(e for e in spec_examples() if key in e)
    parsed = model.model_validate(example)
    assert model.model_validate_json(parsed.model_dump_json()) == parsed
    with pytest.raises(ValidationError, match="extra_forbidden"):
        model.model_validate({**example, "arbitrary": "not allowed"})


def test_visible_when_is_declarative_only():
    with pytest.raises(ValidationError):
        VisibleWhenV1(field="name", op="eval", value="__import__('os')")
    for op in ["eq", "ne", "in", "gte", "lte"]:
        condition = VisibleWhenV1(field="count", op=op, value=2)
        assert VisibleWhenV1.model_validate_json(condition.model_dump_json()) == condition


@pytest.mark.parametrize(
    "cost,currency,valid",
    [(None, None, True), ("1.20", "USD", True), (None, "USD", False), ("1.20", None, False)],
)
def test_cost_currency_pair(cost, currency, valid):
    example = next(e for e in spec_examples() if "supplier_id" in e)
    example.update(unit_cost=cost, currency=currency)
    if valid:
        blank = BlankRevisionV1.model_validate(example)
        assert blank.model_dump(mode="json")["unit_cost"] == cost
    else:
        with pytest.raises(ValidationError):
            BlankRevisionV1.model_validate(example)


def test_manifest_explicit_nulls_and_image_cap():
    body = dict(
        product_id=UUID(int=1),
        snapshot_id=None,
        snapshot_captured_at=None,
        personalization_config_id=None,
        personalization_hash=None,
        evidence_ids=[],
        images=[],
        data_origin="fixture",
        policy_version="v1",
        diagnostics=[],
    )
    assert (
        AnalysisInputManifestV1.model_validate(body).model_dump(mode="json")["snapshot_id"] is None
    )
    with pytest.raises(ValidationError):
        AnalysisInputManifestV1.model_validate(
            {k: v for k, v in body.items() if k != "snapshot_id"}
        )
    image = dict(
        image_id=UUID(int=2), role="unknown", content_key_hash=None, width=None, height=None
    )
    assert (
        len(AnalysisInputManifestV1.model_validate({**body, "images": [image] * 12}).images) == 12
    )
    with pytest.raises(ValidationError):
        AnalysisInputManifestV1.model_validate({**body, "images": [image] * 13})
