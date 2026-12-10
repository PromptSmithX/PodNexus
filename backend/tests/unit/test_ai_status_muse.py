import pytest

from app.api import ai_status
from app.core.settings import get_settings


class _Provider:
    def __init__(self, status):
        self.status = status

    async def action(self, name):
        assert name == "status"
        return self.status


@pytest.mark.parametrize(
    ("status", "ready"),
    [
        ({"connection": "ready", "muse4ai": "running"}, True),
        ({"connection": "connected", "muse4ai": "running"}, True),
        ({"connection": "needs_login", "muse4ai": "running"}, False),
        ({"connection": "error", "muse4ai": "failed"}, False),
    ],
)
async def test_muse_host_ready_connection_is_ready(monkeypatch, status, ready):
    settings = get_settings().model_copy(
        update={"ai_image_provider": "muse", "muse_provider": "host"}
    )
    monkeypatch.setattr(ai_status, "get_provider", lambda _settings: _Provider(status))
    result = await ai_status.get_ai_providers_status(settings)
    image = next(p for p in result if p.operation == "image")
    assert image.ready is ready
