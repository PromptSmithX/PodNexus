from typing import Literal
from uuid import UUID

from pydantic import Field, JsonValue, field_validator

from app.schemas.enums import VisualRole
from app.schemas.extraction import Contract


class VisibleWhenV1(Contract):
    field: str
    op: Literal["eq", "ne", "in", "gte", "lte"]
    value: JsonValue


class IdeaTargetV1(Contract):
    niche: str
    recipient: str
    occasion: list[str]
    emotion: str


class IdeaConceptV1(Contract):
    story: str
    selling_angle: str
    difference: str


class ArtDirectionV1(Contract):
    style: str
    pattern: str
    palette: list[str]
    typography: str


class LayoutZoneV1(Contract):
    id: str
    rect: tuple[float, float, float, float]
    asset_keys: list[str] = Field(default_factory=list)


class LayoutVariantV1(Contract):
    count_range: tuple[int, int]
    strategy: str


class IdeaLayoutV1(Contract):
    coordinate_system: Literal["normalized_0_1", "mm"]
    print_region: str
    template_revision_id: UUID | None
    zones: list[LayoutZoneV1]
    layout_variants: list[LayoutVariantV1]


class IdeaFieldV1(Contract):
    key: str
    type: Literal["integer_select", "enum", "text", "number", "boolean", "image"]
    options: list[JsonValue] | None = None
    required: bool
    repeat_by: str | None = None
    max_length: int | None = Field(None, ge=1)
    min: int | None = None
    max: int | None = None
    visible_when: VisibleWhenV1 | None = None
    layer_slots: list[str] = Field(default_factory=list)


class IdeaDependencyV1(Contract):
    field: str
    visible_when: VisibleWhenV1


class IdeaPersonalizationV1(Contract):
    fields: list[IdeaFieldV1]
    dependencies: list[IdeaDependencyV1]
    overflow_policy: Literal["fit_then_reject", "reject"]
    defaults: dict[str, JsonValue]


class AssetPlanV1(Contract):
    key: str
    kind: str
    variants: list[str] = Field(default_factory=list)
    anchor: str | None = None
    layer_order: int


class VisualRequestV1(Contract):
    role: VisualRole
    reference_policy: Literal["blank_geometry_only", "original_artwork_plus_blank"]


class ProductionV1(Contract):
    status: Literal["concept_only"]

    @field_validator("status", mode="before")
    @classmethod
    def _system_owned_status(cls, value: object) -> str:
        # The pipeline owns this field; a model answer like "ready" must not drop the idea.
        return "concept_only"

    complexity: Literal["low", "medium", "high"]
    risks: list[str]
    designer_checks: list[str]


class ProductIdeaSpecV1(Contract):
    schema_version: Literal["1.0"] = "1.0"
    title_en: str
    summary_vi: str
    market_reference_ids: list[UUID]
    evidence_refs: list[UUID]
    blank_revision_id: UUID
    target: IdeaTargetV1
    concept: IdeaConceptV1
    art_direction: ArtDirectionV1
    layout: IdeaLayoutV1
    personalization: IdeaPersonalizationV1
    asset_plan: list[AssetPlanV1]
    visual_requests: list[VisualRequestV1]
    production: ProductionV1


class ValidationCheckV1(Contract):
    code: str
    passed: bool
    severity: Literal["error", "warning"]
    message: str
    path: str


class ValidationReportV1(Contract):
    checks: list[ValidationCheckV1]


class DesignerBriefV1(Contract):
    schema_version: Literal["1.0"] = "1.0"
    idea_id: UUID
    idea_revision_id: UUID
    revision: int
    spec: ProductIdeaSpecV1
    validation: ValidationReportV1
    constraints: list[str]
    evidence_refs: list[UUID]
    designer_checks: list[str]
