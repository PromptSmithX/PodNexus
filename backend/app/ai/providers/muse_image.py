from app.ai.base import AIErrorCode, AIProviderError
from app.imagegen.provider import (
    MuseCapabilitiesV1,
    Provider,
    ProviderError,
    probe_capabilities,
    validate_image,
)
from app.schemas.ai import (
    GenerationState,
    ImageRequest,
    ProviderCapabilities,
    ProviderHandle,
    ProviderOutput,
    VerifiedImage,
)


class MuseImageProvider:
    """Delegates to W6, retaining its ambiguity/error semantics at the boundary."""

    def __init__(
        self, provider: Provider, capability_cache: MuseCapabilitiesV1 | None = None
    ) -> None:
        self.provider = provider
        self._capability_cache = capability_cache

    async def capabilities(self) -> ProviderCapabilities:
        if self._capability_cache is None:
            self._capability_cache = await probe_capabilities(self.provider)
        caps = self._capability_cache
        return ProviderCapabilities(
            references=caps.reference_image,
            aspect_ratio=False,
            size=False,
            transparent_background=False,
            structured_json=False,
            idempotency=caps.idempotency,
            usage=caps.usage_reporting,
            supported_inputs=["text", "image/png", "image/jpeg", "image/webp"],
        )

    async def submit(self, request: ImageRequest) -> ProviderHandle:
        try:
            body: dict[str, object] = {
                "kind": "image",
                "prompt": request.prompt,
                "repeat": request.repeat,
                "mode": "reference" if request.reference else "text",
                "account": "auto",
            }
            if request.reference is not None:
                validate_image(request.reference.data, request.reference.mime)
                body["reference_id"] = await self.provider.reference(
                    request.reference.data, request.reference.mime
                )
            return ProviderHandle(job_ids=await self.provider.submit(body, request.idempotency_key))
        except ProviderError as exc:
            # W6's possibly charged submissions MUST NOT be retried automatically.
            mapping: dict[str, AIErrorCode] = {
                "needs_login": "auth",
                "quota_limited": "quota",
                "content_refused": "content_blocked",
            }
            raise AIProviderError(
                mapping.get(exc.code, "unavailable"),
                retryable=exc.retryable,
                diagnostics=[exc.code],
            ) from None

    async def poll(self, handle: ProviderHandle) -> GenerationState:
        outputs: list[ProviderOutput] = []
        statuses: list[str] = []
        try:
            for job_id in handle.job_ids:
                job = await self.provider.job(job_id)
                statuses.append(str(job["status"]))
                outputs.extend(
                    ProviderOutput(asset_id=o["asset_id"])
                    for o in job.get("outputs", [])
                    if o.get("kind") == "image" and o.get("available") is not False
                )
        except ProviderError as exc:
            raise AIProviderError(
                "unavailable", retryable=exc.retryable, diagnostics=[exc.code]
            ) from None
        status = (
            "succeeded"
            if statuses and all(s == "succeeded" for s in statuses)
            else "failed"
            if "failed" in statuses
            else "running"
        )
        return GenerationState(status=status, outputs=outputs)

    async def fetch_output(self, output: ProviderOutput) -> VerifiedImage:
        try:
            data, mime = await self.provider.asset(output.asset_id)
            validate_image(data, mime)
            return VerifiedImage(data=data, mime=mime)
        except (ValueError, ProviderError):
            raise AIProviderError("invalid_output") from None
