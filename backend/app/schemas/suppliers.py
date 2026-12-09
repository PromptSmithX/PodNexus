from typing import Literal
from uuid import UUID

from pydantic import Field, JsonValue, model_validator

from app.schemas.enums import Availability, MatchStatus, SupplierApproval, TemplateStatus
from app.schemas.extraction import Contract, DecimalString
from app.schemas.intelligence import ScoreComponentV1


class DimensionsMMV1(Contract):
    width: DecimalString | None = Field(None, gt=0)
    height: DecimalString | None = Field(None, gt=0)
    diameter: DecimalString | None = Field(None, gt=0)
    thickness: DecimalString | None = Field(None, gt=0)


class GeometryShapeV1(Contract):
    rect: tuple[float, float, float, float] | None = None
    polygon: list[tuple[float, float]] | None = Field(None, min_length=3)

    @model_validator(mode="after")
    def one_shape(self) -> "GeometryShapeV1":
        if (self.rect is None) == (self.polygon is None):
            raise ValueError("exactly one of rect or polygon is required")
        if self.rect is not None and (self.rect[2] <= 0 or self.rect[3] <= 0):
            raise ValueError("rectangle dimensions must be positive")
        return self


class PrintRegionGeometryV1(Contract):
    coordinate_system: Literal["normalized_0_1", "mm"]
    canvas_w: float = Field(gt=0)
    canvas_h: float = Field(gt=0)
    safe: list[GeometryShapeV1]
    bleed: list[GeometryShapeV1]
    exclusion: list[GeometryShapeV1]
    side: Literal["front", "back"]


class PrintRegionV1(Contract):
    key: str
    template_id: UUID | None
    required_dpi: int | None = Field(gt=0)
    bleed_mm: DecimalString | None = Field(ge=0)
    safe_mask_ref: str | None
    exclusion_mask_ref: str | None
    allowed_formats: list[str]


class BlankPrintV1(Contract):
    technology: str | None
    sides: int | None = Field(ge=1)
    regions: list[PrintRegionV1]


class PrintTemplateV1(Contract):
    region_key: str = Field(min_length=1)
    status: TemplateStatus
    geometry: PrintRegionGeometryV1 | None
    source_ref: str | None


class SupplierTolerancesV1(Contract):
    size_mm: DecimalString | None = Field(None, ge=0)
    notes: str | None = None


class BlankRevisionV1(Contract):
    schema_version: Literal["1.0"] = "1.0"
    supplier_id: UUID
    sku: str = Field(min_length=1)
    variant_key: str
    product_type: str | None
    material: str | None
    shape: str | None
    shape_mode: Literal["fixed", "custom", "unknown"]
    dimensions_mm: DimensionsMMV1
    print: BlankPrintV1
    market: str
    unit_cost: DecimalString | None = Field(ge=0)
    currency: str | None = Field(pattern=r"^[A-Z]{3}$")
    shipping_cost: DecimalString | None = Field(ge=0)
    lead_time_days: int | None = Field(ge=0)
    availability: Availability
    approval_status: SupplierApproval
    source_evidence_refs: list[str]
    tolerances: SupplierTolerancesV1 | None = None

    @model_validator(mode="after")
    def cost_currency(self) -> "BlankRevisionV1":
        has_cost = self.unit_cost is not None or self.shipping_cost is not None
        if has_cost != (self.currency is not None):
            raise ValueError("currency and a quoted cost must be supplied together")
        if has_cost and not self.market.strip():
            raise ValueError("market required for quoted cost")
        return self


class CatalogImportRowV1(BlankRevisionV1):
    """JSON uses nested fields; CSV serializes nested objects/arrays as JSON cells."""

    templates: list[PrintTemplateV1] = Field(default_factory=list)


class MatchComparisonV1(Contract):
    field: str
    market_value: JsonValue
    supplier_value: JsonValue
    compatible: bool | None
    reason_code: str | None
    evidence_refs: list[str]


class MatchResultV1(Contract):
    status: MatchStatus
    score: DecimalString | None = Field(ge=0, le=1)
    components: list[ScoreComponentV1]
    comparisons: list[MatchComparisonV1]
    reason_codes: list[str]
    required_changes: list[str]
