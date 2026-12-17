from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, JsonValue

from app.schemas.enums import DataOrigin, ImageRole, ObservationBasis, OpportunityStatus
from app.schemas.extraction import (
    Contract,
    DecimalString,
    FieldDiagnostic,
    MarketContext,
    PhysicalSpec,
)


class ManifestImageV1(Contract):
    image_id: UUID
    role: ImageRole
    content_key_hash: str | None
    width: int | None = Field(ge=1)
    height: int | None = Field(ge=1)
    # For option thumbnails: "<field key>: <option label>", so the model can map them.
    label: str | None = Field(None, max_length=200)


class AnalysisInputManifestV1(Contract):
    schema_version: Literal["1.0"] = "1.0"
    product_id: UUID
    snapshot_id: UUID | None
    snapshot_captured_at: datetime | None
    personalization_config_id: UUID | None
    personalization_hash: str | None
    evidence_ids: list[UUID]
    images: list[ManifestImageV1] = Field(max_length=12)
    data_origin: DataOrigin
    policy_version: str
    diagnostics: list[FieldDiagnostic]
    # Pinned observed facts at manifest time (downstream must not read mutable current rows).
    physical_spec: PhysicalSpec | None = None
    market_context: MarketContext | None = None


class ScoreComponentV1(Contract):
    name: str
    weight: DecimalString = Field(ge=0, le=1)
    value: DecimalString | None = Field(ge=0, le=1)
    raw: dict[str, JsonValue]
    evidence_ids: list[UUID]
    missing_reason: str | None


class OpportunityScoreV1(Contract):
    scoring_version: str
    components: list[ScoreComponentV1]
    score: DecimalString | None = Field(ge=0, le=1)
    coverage: DecimalString = Field(ge=0, le=1)
    status: OpportunityStatus


class PhysicalHypothesisV1(Contract):
    field: str
    value: JsonValue
    confidence: Literal["high", "medium", "low"]
    evidence_refs: list[UUID]
    basis: ObservationBasis


class PersonalizationProfileV1(Contract):
    """How the source personalization works, as independent dimensions (not a product type).

    The artwork planner composes its instructions from the dimensions present.
    """

    # Who/what the main artwork shows.
    subject: Literal["drawn_character", "customer_photo", "fixed_scene", "text_only"]
    # Short description of drawn subjects, e.g. "adult woman", "man's lower body", "dog".
    subject_description: str | None = Field(None, max_length=120)
    # Buyer chooses how many people/pets (e.g. 1-6); fixed otherwise.
    subject_count: Literal["fixed", "variable"] = "fixed"
    max_subjects: int = Field(1, ge=1, le=12)
    # Kind of customer photo when subject is customer_photo or a photo field exists.
    photo_kind: Literal["none", "face", "pet", "whole_photo"] = "none"
    # What buyers change.
    stacked_parts: bool = False  # parts of one drawn subject (hair, skin, clothes, patterns)
    # The buyer swaps the whole drawn subject for another kind (a dog breed, an animal, a
    # vehicle model, a whole character) while the scene around it stays.
    swapped_subject: bool = False
    region_patterns: bool = False  # a pattern/colour per print area, no subject
    text_fields: bool = False
    design_choice: bool = False  # a choice that switches the whole design/layout
    # How it is produced.
    print_method: Literal[
        "flat_print", "all_over_print", "wrap_print", "shaped_cutout", "mono_engraving"
    ] = "flat_print"
    # Things an image model cannot draw correctly (star map, real map, barcode ...).
    data_rendered: list[str] = Field(default_factory=list, max_length=4)
    confidence: Literal["high", "medium", "low"] = "medium"


class CreativeFeaturesV1(Contract):
    niche: str | None
    recipients: list[str]
    occasions: list[str]
    emotional_value: str | None
    art_style: str | None
    pattern: str | None
    layout: str | None
    palette: list[str]
    personalization_mechanisms: list[str]
    selling_angle_hypothesis: str | None
    personalization_profile: PersonalizationProfileV1 | None = None


class ProductAnalysisV1(Contract):
    schema_version: Literal["1.0"] = "1.0"
    product_id: UUID
    input_manifest_id: UUID
    physical_hypotheses: list[PhysicalHypothesisV1]
    creative_features: CreativeFeaturesV1
    uncertainties: list[str]
    evidence_refs: list[UUID]
    prompt_version: str
