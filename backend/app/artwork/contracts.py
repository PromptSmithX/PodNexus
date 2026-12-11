"""Versioned layer-first contracts. Customer text is rendered, never generated."""

import re
from enum import StrEnum
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import Field, JsonValue, ValidationInfo, model_validator

from app.schemas.enums import BlockerCode as BlockerCode
from app.schemas.extraction import Contract

Key = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=48)]
# Task keys join a layer id, an option key and a step suffix, so they may be longer.
TaskKey = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=120)]


def to_key(value: str) -> str:
    """Model-written ids/keys like "Navy Blue" or "bg_main" -> "navy-blue" / "bg-main"."""
    key = re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")[:48].strip("-")
    return key or "item"


Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
HexColor = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
Label = Annotated[str, Field(min_length=1, max_length=40)]


class Box(Contract):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(ge=1)
    h: int = Field(ge=1)

    def contains(self, other: "Box") -> bool:
        return (
            self.x <= other.x
            and self.y <= other.y
            and self.x + self.w >= other.x + other.w
            and self.y + self.h >= other.y + other.h
        )


class NormBox(Contract):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def inside(self) -> Self:
        if self.x + self.w > 1 + 1e-9 or self.y + self.h > 1 + 1e-9:
            raise ValueError("normalized box exceeds canvas")
        return self


class Canvas(Contract):
    width: int = Field(ge=1, le=9000)
    height: int = Field(ge=1, le=9000)


class LayerType(StrEnum):
    IMAGE = "image"
    CHOICE = "choice"
    PHOTO = "photo"
    TEXT = "text"


class Framing(StrEnum):
    CANVAS = "canvas"
    BOX = "box"


class MaskShape(StrEnum):
    RECT = "rect"
    ROUNDED_RECT = "rounded_rect"
    ELLIPSE = "ellipse"


class TextStrokeV1(Contract):
    color: HexColor
    width: int = Field(ge=0, le=64)


class ChoiceOptionV1(Contract):
    key: Key
    label: Label
    color_hex: HexColor | None = None
    derivation: Literal["master", "recolor", "generate"]
    prompt_intent: str | None = Field(None, min_length=1, max_length=600)


def validate_options(options: list[ChoiceOptionV1], default: str | None) -> None:
    keys = [o.key for o in options]
    if not keys or len(keys) != len(set(keys)) or default not in keys:
        raise ValueError("choice requires unique options and a valid default")
    if any(o.derivation == "recolor" for o in options):
        if sum(o.derivation == "master" for o in options) != 1:
            raise ValueError("recolors require exactly one master")


class LayerSpecV1(Contract):
    id: Key
    order: int = Field(ge=1)
    type: LayerType
    label: Label
    framing: Framing
    box: Box | None = None
    options: list[ChoiceOptionV1] = Field(default_factory=list)
    default: Key | None = None
    fit: Literal["cover", "contain"] | None = None
    mask_shape: MaskShape | None = None
    corner_radius: int | None = Field(None, ge=0)
    max_length: int | None = Field(None, ge=1, le=64)
    font_id: str | None = None
    color: HexColor | None = None
    strokes: list[TextStrokeV1] = Field(default_factory=list)
    align: Literal["left", "center", "right"] | None = None
    text_transform: Literal["none", "upper", "lower"] | None = None
    curve_radius: int | None = Field(None, gt=0)
    role: str

    @model_validator(mode="after")
    def layer_rules(self) -> Self:
        if self.framing == Framing.BOX and self.box is None:
            raise ValueError("box framing requires box")
        if self.type == LayerType.CHOICE:
            validate_options(self.options, self.default)
        elif self.options:
            raise ValueError("only choice layers have options")
        if self.type == LayerType.PHOTO and any(
            v is None for v in (self.box, self.fit, self.mask_shape)
        ):
            raise ValueError("photo requires box, fit, mask_shape")
        if self.type == LayerType.TEXT and (
            self.box is None or self.max_length is None or not self.font_id or not self.color
        ):
            raise ValueError("text requires box, max_length, font_id, color")
        return self


class ReservedRegionV1(Contract):
    id: Key
    kind: Literal["photo", "text", "safe"]
    box: Box


class SupplierPinV1(Contract):
    blank_revision_id: UUID
    print_template_id: UUID | None = None
    supplier_match_id: UUID | None = None
    external_ids: dict[str, str] = Field(default_factory=dict)
    product_url: str | None = None
    url_kind: Literal["product_detail", "catalog_fallback", "candidate_unverified", "unknown"] = (
        "unknown"
    )
    geometry_status: Literal["verified", "partial", "unknown"] = "unknown"


class PrintSpecV1(Contract):
    width_mm: float | None = Field(None, gt=0, allow_inf_nan=False)
    height_mm: float | None = Field(None, gt=0, allow_inf_nan=False)
    dpi: int | None = Field(None, gt=0)
    source: str


class ArtDirectionV1(Contract):
    style: str
    palette: list[HexColor] = Field(min_length=1, max_length=8)
    lighting: str
    motifs: list[str]
    forbid_baked_personalization: Literal[True] = True


class MockupSpecV1(Contract):
    strategy: Literal["licensed_blank", "flat_artwork_only"]
    width: int | None = Field(None, ge=1)
    height: int | None = Field(None, ge=1)
    print_box: Box | None = None
    rotation_deg: float | None = Field(None, allow_inf_nan=False)
    blocker: str | None = None


class ArtworkPlanV1(Contract):
    schema_version: Literal["artwork-plan.v1"] = "artwork-plan.v1"
    idea_revision_id: UUID
    supplier: SupplierPinV1
    canvas: Canvas
    print: PrintSpecV1
    art_direction: ArtDirectionV1
    layers: list[LayerSpecV1] = Field(min_length=1)
    reserved_regions: list[ReservedRegionV1] = Field(default_factory=list)
    mockup: MockupSpecV1
    package_grade: Literal["production", "draft"]
    blockers: list[BlockerCode] = Field(default_factory=list)
    prompt_version: str
    planner_model: str | None = None

    @model_validator(mode="after")
    def plan_rules(self) -> Self:
        if len({layer.id for layer in self.layers}) != len(self.layers):
            raise ValueError("duplicate layer ids")
        if [layer.order for layer in self.layers] != list(range(1, len(self.layers) + 1)):
            raise ValueError("layers must have contiguous bottom-to-top order")
        canvas = Box(x=0, y=0, w=self.canvas.width, h=self.canvas.height)
        boxes = [layer.box for layer in self.layers] + [r.box for r in self.reserved_regions]
        if any(box is not None and not canvas.contains(box) for box in boxes):
            raise ValueError("box exceeds canvas")
        for layer in self.layers:
            if layer.type in (LayerType.PHOTO, LayerType.TEXT) and layer.box is not None:
                if not any(
                    r.kind == layer.type.value and r.box.contains(layer.box)
                    for r in self.reserved_regions
                ):
                    raise ValueError("photo/text requires matching reserved region")
        if self.package_grade == "production":
            p = self.print
            if self.supplier.geometry_status != "verified":
                raise ValueError("production requires verified geometry")
            if p.width_mm is not None and p.height_mm is not None and p.dpi is not None:
                for mm, px in ((p.width_mm, self.canvas.width), (p.height_mm, self.canvas.height)):
                    if abs(round(mm / 25.4 * p.dpi) - px) / px > 0.01:
                        raise ValueError("px/mm/dpi disagree by more than 1%")
        return self


class DraftLayerV1(Contract):
    id: Key
    type: LayerType
    label: Label
    role: str
    framing: Framing
    box: NormBox | None = None
    options: list[ChoiceOptionV1] = Field(default_factory=list)
    default: Key | None = None
    fit: Literal["cover", "contain"] | None = None
    mask_shape: MaskShape | None = None
    max_length: int | None = Field(None, ge=1, le=64)
    color: HexColor | None = None
    align: Literal["left", "center", "right"] | None = None
    prompt_intent: str | None = Field(None, min_length=1, max_length=600)

    @model_validator(mode="before")
    @classmethod
    def repair_model_draft(cls, data: Any) -> Any:
        """Owner decision 2026-12-10: fix small model slips instead of dropping the whole plan."""
        if not isinstance(data, dict):
            return data
        d = dict(data)
        if isinstance(d.get("id"), str):
            d["id"] = to_key(d["id"])
        if isinstance(d.get("default"), str):
            d["default"] = to_key(d["default"])
        if isinstance(d.get("options"), list):
            d["options"] = [
                {**o, "key": to_key(o["key"])}
                if isinstance(o, dict) and isinstance(o.get("key"), str)
                else o
                for o in d["options"]
            ]
        box = d.get("box")
        if isinstance(box, dict) and all(isinstance(box.get(k), int | float) for k in "xywh"):
            x = min(max(float(box["x"]), 0.0), 0.99)
            y = min(max(float(box["y"]), 0.0), 0.99)
            w = min(max(float(box["w"]), 0.01), 1.0 - x)
            h = min(max(float(box["h"]), 0.01), 1.0 - y)
            d["box"] = {**box, "x": x, "y": y, "w": w, "h": h}
        if d.get("framing") == "box" and not d.get("box"):
            d["framing"] = "canvas"
        if d.get("type") in ("image", "choice") and not d.get("prompt_intent"):
            d["prompt_intent"] = str(d.get("label") or d.get("id") or "artwork layer")[:600]
        if isinstance(d.get("prompt_intent"), str):
            d["prompt_intent"] = d["prompt_intent"][:600]
        options = d.get("options")
        if d.get("type") != "choice":
            d["options"] = []
        elif isinstance(options, list):
            seen: set[str] = set()
            unique = []
            for option in options:
                key = option.get("key") if isinstance(option, dict) else None
                if key and key not in seen:
                    seen.add(key)
                    unique.append(dict(option))
            for o in unique:
                # A recolor needs a target colour; without one the option is generated.
                if o.get("derivation") == "recolor" and not o.get("color_hex"):
                    o["derivation"] = "generate"
            if any(o.get("derivation") == "recolor" for o in unique):
                masters = [o for o in unique if o.get("derivation") == "master"]
                if len(masters) != 1:
                    for o in unique:
                        if o.get("derivation") == "master":
                            o["derivation"] = "recolor"
                    unique[0]["derivation"] = "master"
            d["options"] = unique
            if unique and d.get("default") not in seen:
                d["default"] = unique[0]["key"]
        return d

    @model_validator(mode="after")
    def draft_rules(self) -> Self:
        if self.type in (LayerType.IMAGE, LayerType.CHOICE) and not self.prompt_intent:
            raise ValueError("generated masters require prompt_intent")
        if self.type == LayerType.CHOICE:
            validate_options(self.options, self.default)
        elif self.options:
            raise ValueError("only choices have options")
        if self.framing == Framing.BOX and self.box is None:
            raise ValueError("box framing requires normalized box")
        return self


class LayerPlanDraftV1(Contract):
    concept_title: str
    art_direction: ArtDirectionV1
    layers: list[DraftLayerV1] = Field(min_length=1)
    notes: list[str] = Field(default_factory=list)


class TaskPromptDraftV1(Contract):
    task_key: TaskKey
    prompt: str = Field(min_length=1, max_length=1800)
    negative_constraints: list[str] = Field(default_factory=list, max_length=12)
    qa_expectations: list[str] = Field(default_factory=list)


class PromptSetDraftV1(Contract):
    prompts: list[TaskPromptDraftV1]


class TaskOperation(StrEnum):
    REGION_MASK = "region_mask"
    BASE_CUTOUT = "base_cutout"
    EXTRACT_OVERLAY = "extract_overlay"
    REGION_LAYER = "region_layer"
    GENERATE = "generate"
    NORMALIZE = "normalize"
    RECOLOR = "recolor"
    MASK = "mask"
    PHOTO_GUIDE = "photo_guide"
    FIT_GUIDE = "fit_guide"
    REMOVE_BG = "remove_bg"
    ALIGN = "align"
    LAYOUT_ONLY = "layout_only"
    RESOLVE_MOCKUP = "resolve_mockup"
    COMPOSE = "compose"
    INSPECT = "inspect"
    PACKAGE = "package"


class TaskProvider(StrEnum):
    MUSE = "muse"
    CPU = "cpu"
    GEMINI = "gemini"
    STORAGE = "storage"


class GenerationPromptV1(Contract):
    prompt: str = Field(min_length=1, max_length=3800)
    negative_constraints: list[str] = Field(default_factory=list, max_length=12)
    prompt_version: str
    art_direction_hash: Hash


class TaskSpecV1(Contract):
    task_key: TaskKey
    operation: TaskOperation
    provider: TaskProvider
    layer_id: Key | None = None
    option_key: Key | None = None
    depends_on: list[TaskKey] = Field(default_factory=list)
    input_task_keys: list[TaskKey] = Field(default_factory=list)
    reference_task_keys: list[TaskKey] = Field(default_factory=list)
    params: dict[str, JsonValue] = Field(default_factory=dict)
    prompt: GenerationPromptV1 | None = None
    output_role: str
    output_box: Box | None = None
    qa: list[str] = Field(default_factory=list)
    max_attempts: int = Field(1, ge=1, le=3)
    budget_units: int = Field(0, ge=0)

    @model_validator(mode="after")
    def task_rules(self) -> Self:
        if (self.provider == TaskProvider.MUSE) != (self.operation == TaskOperation.GENERATE):
            raise ValueError("generate uses Muse exclusively")
        if self.operation == TaskOperation.GENERATE:
            if self.prompt is None or self.budget_units < 1:
                raise ValueError("generate requires prompt and budget")
        elif self.operation == TaskOperation.INSPECT:
            if self.provider != TaskProvider.GEMINI:
                raise ValueError("inspect requires Gemini")
        elif self.provider not in (TaskProvider.CPU, TaskProvider.STORAGE) or self.budget_units:
            raise ValueError("deterministic tasks require cpu/storage and zero image budget")
        return self


class TaskGraphV1(Contract):
    schema_version: Literal["task-graph.v1"] = "task-graph.v1"
    plan_hash: Hash
    tasks: list[TaskSpecV1]

    def topological_order(self) -> list[str]:
        tasks = {task.task_key: task for task in self.tasks}
        visited: set[str] = set()
        active: list[str] = []
        result: list[str] = []

        def visit(key: str) -> None:
            if key in active:
                raise ValueError("cycle: " + " -> ".join(active[active.index(key) :] + [key]))
            if key in visited:
                return
            if key not in tasks:
                raise ValueError(f"missing dependency: {key}")
            active.append(key)
            for parent in tasks[key].depends_on:
                visit(parent)
            active.pop()
            visited.add(key)
            result.append(key)

        for key in tasks:
            visit(key)
        return result

    def validate_graph(self, plan: ArtworkPlanV1 | None = None) -> Self:
        keys = {task.task_key for task in self.tasks}
        if len(keys) != len(self.tasks):
            raise ValueError("duplicate task keys")
        outputs = [(t.layer_id, t.option_key, t.output_role) for t in self.tasks]
        if len(set(outputs)) != len(outputs):
            raise ValueError("duplicate output keys")
        for task in self.tasks:
            if not set(task.depends_on) <= keys:
                raise ValueError("missing dependency")
            if not set(task.input_task_keys + task.reference_task_keys) <= set(task.depends_on):
                raise ValueError("inputs and references must be dependencies")
            if plan is not None and task.layer_id is not None:
                layers = {layer.id: layer for layer in plan.layers}
                if task.layer_id not in layers:
                    raise ValueError("unknown plan layer")
                if (
                    layers[task.layer_id].type == LayerType.TEXT
                    and task.operation == TaskOperation.GENERATE
                ):
                    raise ValueError("text layers must never generate images")
        self.topological_order()
        return self

    @model_validator(mode="after")
    def graph_rules(self, info: ValidationInfo) -> Self:
        plan = info.context.get("plan") if isinstance(info.context, dict) else None
        return self.validate_graph(plan)


class TaskState(StrEnum):
    QUEUED = "queued"
    WAITING_DEPENDENCIES = "waiting_dependencies"
    RUNNING = "running"
    SUBMITTED = "submitted"
    RETRY_WAIT = "retry_wait"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED = "blocked"
    AMBIGUOUS = "ambiguous"
    CANCELED = "canceled"
    SKIPPED = "skipped"


class QAStatus(StrEnum):
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"
    UNKNOWN = "unknown"


class QASeverity(StrEnum):
    CRITICAL = "critical"
    MAJOR = "major"
    MINOR = "minor"


class QACheckResultV1(Contract):
    check_id: str
    check_version: str
    status: QAStatus
    severity: QASeverity
    affected_layer_ids: list[Key] = Field(default_factory=list)
    affected_task_keys: list[TaskKey] = Field(default_factory=list)
    evidence: dict[str, JsonValue] = Field(default_factory=dict)
    message: str


class QAPreviewV1(Contract):
    key: Key
    label: str
    storage_key: str
    kind: Literal["qa_preview"] = "qa_preview"


class QAReportV1(Contract):
    schema_version: Literal["artwork-qa.v1"] = "artwork-qa.v1"
    plan_hash: Hash
    asset_hashes: dict[str, Hash] = Field(default_factory=dict)
    checks: list[QACheckResultV1]
    visual_qa: dict[str, JsonValue] | None = None
    overall: QAStatus = QAStatus.UNKNOWN
    previews: list[QAPreviewV1] = Field(default_factory=list)

    @model_validator(mode="after")
    def aggregate(self) -> Self:
        for status in (QAStatus.FAIL, QAStatus.UNKNOWN):
            if any(c.severity == QASeverity.CRITICAL and c.status == status for c in self.checks):
                self.overall = status
                return self
        rank = {QAStatus.PASS: 0, QAStatus.WARN: 1, QAStatus.UNKNOWN: 2, QAStatus.FAIL: 3}
        self.overall = max(
            (c.status for c in self.checks), key=rank.__getitem__, default=QAStatus.UNKNOWN
        )
        return self


class LayraPrintV0(Contract):
    widthMm: float | None = Field(None, gt=0)
    heightMm: float | None = Field(None, gt=0)
    dpi: int | None = Field(None, gt=0)


class LayraLayerV0(Contract):
    folder: Key | None = None
    type: LayerType
    label: str
    framing: Framing | None = None
    default: Key | None = None
    box: Box | None = None
    fit: Literal["cover", "contain"] | None = None
    maxLength: int | None = Field(None, ge=1, le=64)
    font: str | None = None
    color: HexColor | None = None
    strokes: list[TextStrokeV1] | None = None
    align: Literal["left", "center", "right"] | None = None


class LayraMockupV0(Contract):
    folder: Key
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    printBox: Box
    rotation: float | None = None


class LayraGenerationV0(Contract):
    tool: str
    model: str
    upscaler: str
    notes: str


class LayraRightsV0(Contract):
    fonts: str
    referenceImages: str
    humanEdited: bool


class LayraManifestV0(Contract):
    schemaVersion: Literal["layra-artwork-package.v0"] = "layra-artwork-package.v0"
    id: Key
    title: str
    canvas: Canvas
    print: LayraPrintV0
    layers: list[LayraLayerV0]
    mockups: list[LayraMockupV0]
    generation: LayraGenerationV0
    rights: LayraRightsV0

    def model_dump(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        kwargs["exclude_none"] = True
        return super().model_dump(*args, **kwargs)

    def model_dump_json(self, *args: Any, **kwargs: Any) -> str:
        kwargs["exclude_none"] = True
        return super().model_dump_json(*args, **kwargs)


class PackageStatus(StrEnum):
    DRAFT = "draft"
    PACKAGE_VALIDATED = "package_validated"
    INVALID = "invalid"


class LayraStatus(StrEnum):
    WAITING_LAYRA_IMPORT = "waiting_layra_import"
    LAYRA_IMPORTED = "layra_imported"


# Names used by the master-spec overview; canonical v1 names above stay frozen.
LayerSpec = LayerSpecV1
GenerationTaskSpecV1 = TaskSpecV1
QAResultV1 = QAReportV1
