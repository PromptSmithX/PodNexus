from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, JsonValue

from app.artwork.contracts import (
    ArtworkPlanV1,
    Box,
    Canvas,
    GenerationPromptV1,
    Key,
    LayerSpecV1,
    LayraManifestV0,
    LayraStatus,
    PackageStatus,
    QAReportV1,
    TaskKey,
    TaskOperation,
    TaskProvider,
    TaskState,
)
from app.schemas.extraction import Contract


class ArtworkTaskViewV1(Contract):
    task_key: TaskKey
    operation: TaskOperation
    provider: TaskProvider
    layer_id: Key | None = None
    option_key: Key | None = None
    state: TaskState
    depends_on: list[TaskKey]
    attempt: int
    blocked_reason: str | None = None
    prompt: GenerationPromptV1 | None = None
    asset_ids: list[UUID] = Field(default_factory=list)
    image_generation_id: UUID | None = None


class ArtworkPlanViewV1(Contract):
    plan: ArtworkPlanV1
    plan_id: UUID
    revision: int
    status: Literal["draft", "executable", "blocked", "superseded"]
    tasks: list[ArtworkTaskViewV1]


class ArtworkAssetViewV1(Contract):
    id: UUID
    layer_id: Key | None = None
    option_key: Key | None = None
    role: str
    mime: str
    width: int | None = None
    height: int | None = None
    has_alpha: bool
    sha256: str
    stale: bool
    provenance: dict[str, JsonValue]
    download_url: str


class QAReportViewV1(Contract):
    id: UUID
    plan_id: UUID
    input_hash: str
    rules_version: str
    report: QAReportV1


class ArtworkPackageViewV1(Contract):
    id: UUID
    plan_id: UUID
    idea_id: UUID
    version: int
    status: PackageStatus
    layra_status: LayraStatus
    manifest: LayraManifestV0
    manifest_sha256: str | None = None
    zip_sha256: str | None = None
    size_bytes: int | None = None
    validation: dict[str, JsonValue]
    stale: bool
    download_url: str | None = None


# A choice is "<layer>" = option; a member slot is "<slot>" = group ("" = empty slot) and
# "<slot>/<layer>" = option of that member type's layer.
ChoiceKey = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*(/[a-z0-9]+(-[a-z0-9]+)*)?$")]
ChoiceValue = Annotated[str, Field(pattern=r"^([a-z0-9]+(-[a-z0-9]+)*)?$", max_length=48)]


class ArtworkRetryV1(Contract):
    confirm_ambiguous: bool = False


class ArtworkPreviewV1(Contract):
    choices: dict[ChoiceKey, ChoiceValue] = Field(default_factory=dict)
    texts: dict[Key, str] = Field(default_factory=dict)
    photo: Literal["portrait", "landscape", "none"] = "none"


class ArtworkStackLayerV1(Contract):
    """One layer as the live preview stacks it (text: the layout placed on the art)."""

    spec: LayerSpecV1
    asset_id: str | None = None
    option_asset_ids: dict[str, str] = Field(default_factory=dict)
    sample_text: str | None = None


class ArtworkStackMockupV1(Contract):
    """The layer-stack mockup: template.json plus the asset id of each template file."""

    template: dict[str, JsonValue]
    files: dict[str, str]


class SlotAnchorV1(Contract):
    x: float
    y: float


class ArtworkStackSlotV1(Contract):
    """A place where the buyer puts one member: its member types and its name layers."""

    id: Key
    label: str
    box: Box | None = None
    anchor: SlotAnchorV1 | None = None
    default_group: Key
    groups: list[Key]
    name_layer_ids: list[Key] = Field(default_factory=list)


class ArtworkStackV1(Contract):
    plan_id: UUID
    canvas: Canvas
    layers: list[ArtworkStackLayerV1]
    # Member slots (empty for a design without member types), in layer order.
    slots: list[ArtworkStackSlotV1] = Field(default_factory=list)
    # Fewest slots the buyer keeps on.
    min_members: int = 1
    members_region: Box | None = None
    group_content_boxes: dict[str, Box] = Field(default_factory=dict)
    group_scene_boxes: dict[str, Box] = Field(default_factory=dict)
    fonts: dict[str, str] = Field(default_factory=dict)
    mockup: ArtworkStackMockupV1 | None = None
