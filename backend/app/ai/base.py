from typing import Literal, Protocol

from app.schemas.ai import (
    GenerationState,
    ImageRequest,
    ProviderCapabilities,
    ProviderHandle,
    ProviderOutput,
    StructuredRequest,
    StructuredResult,
    VerifiedImage,
    VisionRequest,
)

AIErrorCode = Literal[
    "auth",
    "quota",
    "rate_limited",
    "content_blocked",
    "invalid_request",
    "invalid_output",
    "output_truncated",
    "timeout",
    "network",
    "unavailable",
    "model_not_found",
    "disabled",
    "budget_exceeded",
]


class AIProviderError(Exception):
    def __init__(
        self,
        code: AIErrorCode,
        *,
        retryable: bool = False,
        retry_after: float | None = None,
        diagnostics: list[str] | None = None,
    ) -> None:
        self.code = code
        self.retryable = retryable
        self.retry_after = retry_after
        self.diagnostics = diagnostics or []
        super().__init__(code)


class VisionProvider(Protocol):
    async def analyze(self, request: VisionRequest) -> StructuredResult: ...


class ReasoningProvider(Protocol):
    async def generate(self, request: StructuredRequest) -> StructuredResult: ...


class ImageProvider(Protocol):
    async def capabilities(self) -> ProviderCapabilities: ...
    async def submit(self, request: ImageRequest) -> ProviderHandle: ...
    async def poll(self, handle: ProviderHandle) -> GenerationState: ...
    async def fetch_output(self, output: ProviderOutput) -> VerifiedImage: ...
