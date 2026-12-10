"""GET-only official Printify v1 catalog transport with bounded retries and pacing."""

import asyncio
import random
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
from pydantic import TypeAdapter, ValidationError

from app.core.settings import Settings
from app.suppliers.connectors.base import (
    ConnectorError,
    PrintifyBlueprint,
    PrintifyProvider,
    PrintifyVariant,
    SizeGuide,
)


class PrintifyConnector:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        rng: random.Random | None = None,
        requests_used: int = 0,
        before_request: Callable[[int], None] | None = None,
        before_wait: Callable[[float], None] | None = None,
    ) -> None:
        self.settings, self.sleep = settings, sleep or asyncio.sleep
        self.rng = rng or random.Random()
        self.requests = requests_used
        self.before_request = before_request
        self.before_wait = before_wait
        self.semaphore = asyncio.Semaphore(settings.printify_max_concurrency)
        self.pacing = asyncio.Lock()
        token = settings.printify_api_token
        self.configured = bool(token and token.get_secret_value())
        self.client = httpx.AsyncClient(
            base_url=settings.printify_api_base,
            headers={
                "Authorization": f"Bearer {token.get_secret_value() if token else ''}",
                "User-Agent": settings.printify_user_agent,
            },
            trust_env=False,
            timeout=30,
            follow_redirects=False,
            transport=transport,
        )

    async def __aenter__(self) -> "PrintifyConnector":
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.client.aclose()

    def retry_after(self, value: str | None) -> float:
        try:
            return max(0, float(value or "0"))
        except ValueError:
            try:
                return max(
                    0, (parsedate_to_datetime(value or "") - datetime.now(UTC)).total_seconds()
                )
            except (ValueError, TypeError, OverflowError):
                return 0

    async def wait(self, delay: float) -> None:
        if self.before_wait:
            self.before_wait(delay)
        await self.sleep(delay)

    async def get(self, path: str) -> Any:
        if not self.configured:
            raise ConnectorError("BLOCKED_NO_CREDENTIALS")
        failures = limited = 0
        async with self.semaphore:
            while True:
                async with self.pacing:
                    if self.requests >= self.settings.printify_max_requests_per_sync:
                        raise ConnectorError("printify_request_budget", retryable=True)
                    if self.requests:
                        await self.wait(
                            self.rng.uniform(
                                self.settings.printify_min_delay_seconds,
                                max(
                                    self.settings.printify_min_delay_seconds,
                                    self.settings.printify_max_delay_seconds,
                                ),
                            )
                        )
                    self.requests += 1
                    if self.before_request:
                        self.before_request(self.requests)
                    try:
                        response = await self.client.get(path)
                    except httpx.TransportError:
                        response = None
                if response is not None:
                    if response.status_code in {401, 403}:
                        raise ConnectorError("BLOCKED_NO_CREDENTIALS")
                    if response.status_code == 404:
                        raise ConnectorError("printify_not_found")
                    if response.status_code == 429:
                        if limited >= 5:
                            raise ConnectorError("printify_rate_limited", retryable=True)
                        limited += 1
                        await self.wait(
                            max(
                                self.retry_after(response.headers.get("Retry-After")),
                                2 ** (limited - 1),
                            )
                            + self.rng.uniform(0, 1)
                        )
                        continue
                    if response.status_code < 500:
                        if response.status_code != 200:
                            raise ConnectorError("printify_http_error")
                        try:
                            return response.json()
                        except ValueError:
                            raise ConnectorError("printify_invalid_json") from None
                if failures >= 3:
                    raise ConnectorError("printify_unavailable", retryable=True)
                await self.wait(2**failures + self.rng.uniform(0, 1))
                failures += 1

    async def parse[T](self, path: str, schema: type[T]) -> T:
        payload = await self.get(path)
        try:
            return TypeAdapter(schema).validate_python(payload)
        except ValidationError:
            raise ConnectorError("printify_invalid_payload") from None

    async def list_blueprints(self) -> list[PrintifyBlueprint]:
        return await self.parse("/v1/catalog/blueprints.json", list[PrintifyBlueprint])

    async def blueprint(self, blueprint_id: int) -> PrintifyBlueprint:
        return await self.parse(f"/v1/catalog/blueprints/{blueprint_id}.json", PrintifyBlueprint)

    async def providers(self, blueprint_id: int) -> list[PrintifyProvider]:
        return await self.parse(
            f"/v1/catalog/blueprints/{blueprint_id}/print_providers.json", list[PrintifyProvider]
        )

    async def variants(self, blueprint_id: int, provider_id: int) -> list[PrintifyVariant]:
        payload = await self.get(
            f"/v1/catalog/blueprints/{blueprint_id}/print_providers/{provider_id}/variants.json?show-out-of-stock=1"
        )
        try:
            return TypeAdapter(list[PrintifyVariant]).validate_python(payload["variants"])
        except (ValidationError, KeyError, TypeError):
            raise ConnectorError("printify_invalid_payload") from None

    async def size_guide(self, blueprint_id: int) -> SizeGuide:
        try:
            return await self.parse(
                f"/v1/catalog/blueprints/{blueprint_id}/size_guide.json", SizeGuide
            )
        except ConnectorError as exc:
            if exc.code == "printify_not_found":
                return SizeGuide()
            raise
