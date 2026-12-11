from typing import Literal
from uuid import UUID

from pydantic import Field, JsonValue

from app.artwork.contracts import (
    ArtworkPlanV1,
    GenerationPromptV1,
    Key,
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
    depends_on: list[Key]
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


class ArtworkRetryV1(Contract):
    confirm_ambiguous: bool = False


class ArtworkPreviewV1(Contract):
    choices: dict[Key, Key] = Field(default_factory=dict)
    texts: dict[Key, str] = Field(default_factory=dict)
    photo: Literal["portrait", "landscape", "none"] = "none"
