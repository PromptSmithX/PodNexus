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


class ProductAnalysisV1(Contract):
    schema_version: Literal["1.0"] = "1.0"
    product_id: UUID
    input_manifest_id: UUID
    physical_hypotheses: list[PhysicalHypothesisV1]
    creative_features: CreativeFeaturesV1
    uncertainties: list[str]
    evidence_refs: list[UUID]
    prompt_version: str
