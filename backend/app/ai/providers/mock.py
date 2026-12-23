"""Deterministic schema specimens, not inferred business facts.

Owners may register explicit SYNTHETIC fixture factories in test/demo bootstrap.
No mock provider is selected as a fallback for a configured provider failure.
"""

import hashlib
import json
from collections.abc import Callable
from typing import Any
from uuid import UUID

from app.schemas.ai import ProviderUsage, StructuredRequest, StructuredResult, VisionRequest

FixtureFactory = Callable[[str, dict[str, Any]], dict[str, Any]]


def schema_specimen(schema: dict[str, Any], digest: str) -> dict[str, Any]:
    def value(node: dict[str, Any], depth: int = 0) -> Any:
        if depth > 30:
            raise ValueError("recursive mock schema requires a registered fixture factory")
        if "$ref" in node:
            ref = node["$ref"]
            if not ref.startswith("#/$defs/"):
                raise ValueError("mock only supports local schema references")
            return value(schema["$defs"][ref.rsplit("/", 1)[1]], depth + 1)
        if "const" in node:
            return node["const"]
        if "enum" in node:
            return node["enum"][0]
        if "anyOf" in node:
            choices = node["anyOf"]
            if any(c.get("type") == "null" for c in choices):
                return None
            return value(choices[0], depth + 1)
        kind = node.get("type")
        if kind == "object":
            return {
                k: value(v, depth + 1)
                for k, v in node.get("properties", {}).items()
                if k in node.get("required", [])
            }
        if kind == "array":
            if "prefixItems" in node:
                return [value(i, depth + 1) for i in node["prefixItems"]]
            return [value(node.get("items", {}), depth + 1) for _ in range(node.get("minItems", 0))]
        if kind == "string":
            if node.get("format") == "uuid":
                return str(UUID(digest[:32]))
            if node.get("format") == "date-time":
                return "2000-01-01T00:00:00Z"
            return "[MOCK] SYNTHETIC " + digest[:12]
        if kind in {"integer", "number"}:
            return max(node.get("minimum", 0), node.get("exclusiveMinimum", -1) + 1)
        if kind == "boolean":
            return False
        return None

    result = value(schema)
    if not isinstance(result, dict):
        raise ValueError("structured output schema must be an object")
    return result


class MockStructuredProvider:
    def __init__(self, fixtures: dict[str, FixtureFactory] | None = None) -> None:
        self.fixtures = fixtures or {}

    async def generate(self, request: StructuredRequest) -> StructuredResult:
        # Text requests ignore attached images, so their fixture keys stay stable.
        vision = isinstance(request, VisionRequest)
        digest = hashlib.sha256(
            request.model_dump_json(exclude=None if vision else {"images"}).encode()
        )
        if vision:
            for image in request.images:
                digest.update(image.mime.encode())
                digest.update(image.data)
        key = digest.hexdigest()
        schema = request.response_json_schema
        factory = self.fixtures.get(str(schema.get("title")))
        result = schema_specimen(schema, key) if factory is None else factory(key, schema)
        return StructuredResult(
            parsed_json=result,
            raw_text=json.dumps(result),
            usage=ProviderUsage(),
            provider="mock",
            model=None,
            latency_ms=0,
            finish_reason="[MOCK] stop",
        )

    async def analyze(self, request: VisionRequest) -> StructuredResult:
        return await self.generate(request)
