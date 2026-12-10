"""In-process fake Printify HTTP transport backed by local SYNTHETIC fixtures."""

import json
from pathlib import Path
from typing import Any

import httpx

FIXTURES_DIR = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "printify"


def _load_json(name: str) -> Any:
    return json.loads((FIXTURES_DIR / f"{name}.json").read_text(encoding="utf-8"))


def fixture_printify_transport() -> httpx.MockTransport:
    """Return a deterministic MockTransport serving tests/fixtures/printify payloads."""
    blueprints = _load_json("blueprints")
    detail = _load_json("detail")
    providers = _load_json("providers")
    variants = _load_json("variants")
    size_guide = _load_json("size_guide")

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("blueprints.json"):
            return httpx.Response(200, json=blueprints)
        if path.endswith("size_guide.json"):
            return httpx.Response(200, json=size_guide)
        if path.endswith("print_providers.json"):
            return httpx.Response(200, json=providers)
        if path.endswith("variants.json"):
            return httpx.Response(200, json=variants)
        payload = dict(detail)
        if "990002" in path:
            payload.update(id=990002, title="SYNTHETIC Ceramic Mug")
        return httpx.Response(200, json=payload)

    return httpx.MockTransport(handler)
