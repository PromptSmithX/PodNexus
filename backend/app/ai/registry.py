from dataclasses import dataclass

from app.ai.base import AIProviderError, ImageProvider, ReasoningProvider, VisionProvider
from app.ai.providers.gemini import GeminiProvider
from app.ai.providers.mock import MockStructuredProvider
from app.ai.providers.muse_image import MuseImageProvider
from app.core.settings import Settings, ai_live_ready
from app.imagegen.provider import MockProvider, get_provider
from app.schemas.enums import ProviderProfile, WorkflowMode


@dataclass(frozen=True)
class Providers:
    vision: VisionProvider
    reasoning: ReasoningProvider
    image: ImageProvider


def build_providers(
    settings: Settings, profile: ProviderProfile, *, mode: WorkflowMode
) -> Providers:
    if profile == ProviderProfile.MOCK:
        mock = MockStructuredProvider()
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

    def gemini(model: str) -> GeminiProvider:
        return GeminiProvider(
            api_key=api_key,
            model=model,
            timeout_seconds=settings.ai_request_timeout_seconds,
        )

    image = MockProvider() if settings.ai_image_provider == "mock" else get_provider(settings)
    return Providers(
        gemini(settings.ai_vision_model),
        gemini(settings.ai_reasoning_model),
        MuseImageProvider(image),
    )
