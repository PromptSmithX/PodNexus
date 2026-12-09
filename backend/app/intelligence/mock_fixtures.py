"""Deterministic SYNTHETIC examples grounded only in pinned observations."""

from typing import Any
from uuid import UUID

from app.ai.providers.mock import FixtureFactory, MockStructuredProvider
from app.intelligence.prompts.vision_v1 import PROMPT_VERSION
from app.schemas.intelligence import CreativeFeaturesV1, ProductAnalysisV1


def fixture_factory(bundle: dict[str, Any], manifest_id: UUID) -> FixtureFactory:
    def create(digest: str, schema: dict[str, Any]) -> dict[str, Any]:
        observed = bundle["observed"]
        title = (bundle.get("title") or "").lower()
        niche = next(
            (
                word
                for word in ("friendship", "family", "pet", "memorial", "coastal", "winter")
                if word in title
            ),
            None,
        )
        personalization = bundle.get("personalization") or {}
        result = ProductAnalysisV1(
            product_id=bundle["manifest"]["product_id"],
            input_manifest_id=manifest_id,
            physical_hypotheses=[],
            creative_features=CreativeFeaturesV1(
                niche=f"[MOCK] {niche}" if niche else None,
                recipients=[],
                occasions=[],
                emotional_value=None,
                art_style=None,
                pattern=None,
                layout=f"[MOCK] {observed['shape']} printable form"
                if observed.get("shape")
                else None,
                palette=[],
                personalization_mechanisms=[
                    f"[MOCK] {m}" for m in personalization.get("mechanisms", [])
                ],
                selling_angle_hypothesis=None,
            ),
            uncertainties=["[MOCK] SYNTHETIC analysis; visual style unverified"],
            evidence_refs=bundle["manifest"]["evidence_ids"],
            prompt_version=PROMPT_VERSION,
        )
        return result.model_dump(mode="json")

    return create


def with_fixtures(
    provider: MockStructuredProvider, bundle: dict[str, Any], manifest_id: UUID
) -> MockStructuredProvider:
    fixtures = {"ProductAnalysisV1": fixture_factory(bundle, manifest_id)} | provider.fixtures
    return MockStructuredProvider(fixtures)
