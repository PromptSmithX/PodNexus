"""Typed supplier transport boundary; errors never retain upstream bodies or requests."""

from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field


class EvidenceModel(BaseModel):
    model_config = ConfigDict(extra="allow")


class PrintifyBlueprint(EvidenceModel):
    id: int = Field(gt=0)
    title: str
    description: str | None = None


class PrintifyProvider(EvidenceModel):
    id: int = Field(gt=0)
    title: str


class Placeholder(EvidenceModel):
    position: str = Field(min_length=1)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    decoration_method: str | None = None


class PrintifyVariant(EvidenceModel):
    id: int = Field(gt=0)
    title: str
    options: dict[str, str] = Field(default_factory=dict)
    placeholders: list[Placeholder] = Field(default_factory=list)
    is_available: bool | None = None


class SizeRange(EvidenceModel):
    from_: str | None = Field(None, alias="from")
    to: str | None = None


class SizeType(EvidenceModel):
    name: str
    units: str
    ranges: list[SizeRange]


class SizeGuide(EvidenceModel):
    sizes: list[str] = Field(default_factory=list)
    types: list[SizeType] = Field(default_factory=list)


class ConnectorError(Exception):
    def __init__(self, code: str, *, retryable: bool = False) -> None:
        self.code, self.retryable = code, retryable
        self.action = (
            "Kiểm tra token Printify và quyền catalog.read."
            if code == "BLOCKED_NO_CREDENTIALS"
            else "Thử đồng bộ lại danh mục Printify."
        )
        super().__init__(code)


class SupplierConnector(Protocol):
    async def list_blueprints(self) -> list[PrintifyBlueprint]: ...
    async def blueprint(self, blueprint_id: int) -> PrintifyBlueprint: ...
    async def providers(self, blueprint_id: int) -> list[PrintifyProvider]: ...
    async def variants(self, blueprint_id: int, provider_id: int) -> list[PrintifyVariant]: ...
    async def size_guide(self, blueprint_id: int) -> SizeGuide: ...
