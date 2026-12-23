from dataclasses import dataclass

from app.ai.base import AIProviderError, ImageProvider, ReasoningProvider, VisionProvider
from app.ai.providers.gemini import GeminiProvider
from app.ai.providers.mock import MockStructuredProvider
from app.ai.providers.muse_image import MuseImageProvider
from app.artwork.mock_fixtures import register_fixtures
from app.core.settings import Settings, ai_live_ready
from app.imagegen.provider import MockProvider, get_provider
from app.schemas.enums import ProviderProfile, WorkflowMode


@dataclass(frozen=True)
class Providers:
    vision: VisionProvider
    reasoning: ReasoningProvider
    image: ImageProvider


def _visual_qa_fixture(digest: str, schema: dict[str, object]) -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "safe_region_ok": True,
        "subject_count_ok": True,
        "unwanted_text_or_watermark": False,
        "matches_brief": True,
        "verdict": "passed",
        "reasons": ["[MOCK] SYNTHETIC visual QA passed"],
    }


def build_providers(
    settings: Settings, profile: ProviderProfile, *, mode: WorkflowMode
) -> Providers:
    if profile == ProviderProfile.MOCK:
        mock = MockStructuredProvider(fixtures={"VisualQARubricV1": _visual_qa_fixture})
        register_fixtures(mock)
        return Providers(mock, mock, MuseImageProvider(MockProvider()))
    # A fixture run can NEVER perform paid work, even with configured requested.
    if mode == WorkflowMode.FIXTURE:
        raise AIProviderError("disabled", diagnostics=["fixture_configured_forbidden"])
    ready, reasons = ai_live_ready(settings)
    if not ready:
        raise AIProviderError("disabled", diagnostics=reasons)
    if settings.ai_vision_provider != "gemini" or settings.ai_reasoning_provider != "gemini":
        raise AIProviderError("disabled", diagnostics=["gemini_provider_required"])
    assert settings.gemini_api_key and settings.ai_vision_model and settings.ai_reasoning_model
    api_key = settings.gemini_api_key.get_secret_value()

    def gemini(
        model: str, thinking_level: str | None = None, fallback: str | None = None
    ) -> GeminiProvider:
        return GeminiProvider(
            api_key=api_key,
            model=model,
            timeout_seconds=settings.ai_request_timeout_seconds,
            thinking_level=thinking_level,
            fallback_model=fallback,
        )

    image = MockProvider() if settings.ai_image_provider == "mock" else get_provider(settings)
    return Providers(
        gemini(settings.ai_vision_model),
        gemini(
            settings.ai_reasoning_model,
            settings.ai_reasoning_thinking_level or None,
            settings.ai_reasoning_fallback_model or None,
        ),
        MuseImageProvider(image),
    )
