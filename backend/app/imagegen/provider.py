import asyncio
import hashlib
import io
import json
import re
from datetime import datetime
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict, Field

from app.core.settings import Settings
from app.models import utcnow

MAX_IMAGE = 20 * 1024 * 1024
MESSAGES = {
    "needs_login": "Vui lòng đăng nhập Muse.",
    "quota_limited": "Tài khoản Muse đã hết lượt tạo ảnh.",
    "rate_limited": "Muse đang giới hạn tốc độ (quá nhiều yêu cầu cùng lúc). Hệ thống sẽ tự thử lại.",
    "content_refused": "Muse từ chối nội dung này.",
    "submit_ambiguous": "Chưa rõ Muse đã nhận yêu cầu hay chưa. Kiểm tra trong Muse trước khi thử lại để tránh tạo trùng.",
    "bridge_unavailable": "Không kết nối được Muse4AI. Kiểm tra ứng dụng trên máy chủ.",
    "bridge_unreachable": "Không kết nối được Muse4AI. Kiểm tra ứng dụng trên máy chủ.",
    "provider_error": "Muse không thể hoàn tất yêu cầu.",
    "output_missing": "Muse hoàn tất nhưng không trả về ảnh tải được.",
    "deadline_exceeded": "Quá thời gian chờ Muse. Kiểm tra công việc trong Muse.",
}


class ProviderError(Exception):
    def __init__(self, code: str, *, retryable: bool = False) -> None:
        self.code = code
        self.retryable = retryable
        super().__init__(MESSAGES.get(code, MESSAGES["provider_error"]))


def map_error(code: str | None) -> str:
    code = (code or "").lower()
    if code in {
        "needs_login",
        "login_required",
        "unauthenticated",
        "session_expired",
        "checkpoint",
    }:
        return "needs_login"
    if code in {"rate_limited", "rate_limit", "too_many_requests"}:
        return "rate_limited"
    if code in {"quota", "credits", "quota_limit", "quota_limited"}:
        return "quota_limited"
    if code in {"content_refused", "refused", "safety"}:
        return "content_refused"
    if code in {"ambiguous_submit", "submit_ambiguous"}:
        return "submit_ambiguous"
    return "provider_error"


def identifier(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value):
        raise ProviderError("provider_error")
    return value


def validate_image(data: bytes, mime: str | None = None) -> str:
    if len(data) > MAX_IMAGE:
        raise ValueError("Ảnh tối đa 20 MiB.")
    try:
        with Image.open(io.BytesIO(data)) as image:
            detected = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}.get(
                image.format or ""
            )
            if not detected or max(image.size) > 8192 or image.width * image.height > 40_000_000:
                raise ValueError("Chỉ nhận PNG, JPEG, WEBP tối đa 8192 px và 40 triệu điểm ảnh.")
            image.verify()
    except (OSError, Image.DecompressionBombError):
        raise ValueError("Ảnh không hợp lệ.") from None
    if mime and mime != detected:
        raise ValueError("Định dạng ảnh không khớp nội dung.")
    return detected


class Provider(Protocol):
    async def action(self, action: str) -> dict[str, Any]: ...
    async def reference(self, data: bytes, mime: str) -> str: ...
    async def submit(self, body: dict[str, Any], key: str) -> list[str]: ...
    async def job(self, job_id: str) -> dict[str, Any]: ...
    async def asset(self, asset_id: str) -> tuple[bytes, str]: ...


class HostProvider:
    def __init__(
        self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.settings = settings
        self.transport = transport
        url = urlsplit(settings.muse_host_url)
        if (
            url.scheme != "http"
            or url.hostname not in {"host.docker.internal", "127.0.0.1", "localhost", "::1"}
            or url.username
            or url.password
            or url.path not in {"", "/"}
            or url.query
            or url.fragment
        ):
            raise ValueError("MUSE_HOST_URL must name the configured local host helper")

    async def request(
        self,
        method: str,
        path: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        submit: bool = False,
    ) -> tuple[bytes, str]:
        try:
            token = self.settings.muse_host_token_file.read_text().strip()
            if not re.fullmatch(r"[a-f0-9]{64}", token):
                raise OSError("invalid token")
        except OSError:
            raise ProviderError("bridge_unavailable", retryable=not submit) from None
        request_headers = {"Authorization": f"Bearer {token}", **(headers or {})}
        try:
            async with (
                asyncio.timeout(70),
                httpx.AsyncClient(
                    transport=self.transport, timeout=70, follow_redirects=False, trust_env=False
                ) as client,
            ):
                async with client.stream(
                    method,
                    self.settings.muse_host_url.rstrip("/") + path,
                    content=body,
                    headers=request_headers,
                ) as response:
                    chunks: list[bytes] = []
                    size = 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > (
                            MAX_IMAGE if path.startswith("/v1/assets/") else 2 * 1024 * 1024
                        ):
                            raise ProviderError("submit_ambiguous" if submit else "provider_error")
                        chunks.append(chunk)
                    data = b"".join(chunks)
                    if not 200 <= response.status_code < 300:
                        try:
                            problem = json.loads(data)
                            raw_code = problem.get("code") if isinstance(problem, dict) else None
                        except ValueError:
                            raw_code = None
                        if (
                            submit
                            and response.status_code == 503
                            and raw_code == "bridge_unreachable"
                        ):
                            raise ProviderError("bridge_unreachable", retryable=True)
                        if submit and (
                            response.status_code >= 500
                            or response.status_code in {408, 409}
                            or 300 <= response.status_code < 400
                        ):
                            raise ProviderError("submit_ambiguous")
                        code = map_error(raw_code if isinstance(raw_code, str) else None)
                        if submit and code == "provider_error":
                            muse_problem = (
                                isinstance(raw_code, str)
                                and bool(raw_code)
                                and (
                                    response.headers.get("content-type", "").split(";")[0]
                                    == "application/problem+json"
                                    or raw_code
                                    in {
                                        "invalid_api_key",
                                        "invalid_request",
                                        "capability_unavailable",
                                        "body_too_large",
                                        "insufficient_scope",
                                    }
                                )
                            )
                            if not muse_problem:
                                raise ProviderError("submit_ambiguous")
                        if code == "provider_error":
                            code = {
                                401: "needs_login",
                                403: "needs_login",
                                429: "rate_limited",
                            }.get(response.status_code, code)
                        raise ProviderError(
                            code,
                            retryable=code == "rate_limited"
                            or (not submit and response.status_code >= 500),
                        )
                    return data, response.headers.get("content-type", "").split(";")[0]
        except httpx.ConnectError:
            raise ProviderError("bridge_unreachable", retryable=True) from None
        except (httpx.HTTPError, TimeoutError):
            raise ProviderError(
                "submit_ambiguous" if submit else "bridge_unavailable", retryable=not submit
            ) from None

    async def json(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        submit: bool = False,
    ) -> dict[str, Any]:
        import json

        data, _ = await self.request(
            method,
            path,
            body=json.dumps(payload).encode() if payload else None,
            headers={"Content-Type": "application/json", **(headers or {})},
            submit=submit,
        )
        try:
            value: Any = json.loads(data)
            if not isinstance(value, dict):
                raise ValueError()
            return value
        except ValueError:
            raise ProviderError("submit_ambiguous" if submit else "provider_error") from None

    async def action(self, action: str) -> dict[str, Any]:
        if action not in {"status", "ensure", "login", "signout", "use-bundled"}:
            raise ValueError("Unknown helper action")
        return await self.json("GET" if action == "status" else "POST", f"/pod/{action}")

    async def reference(self, data: bytes, mime: str) -> str:
        import json

        raw, _ = await self.request(
            "POST",
            "/v1/references",
            body=data,
            headers={"Content-Type": mime, "X-File-Name": "reference"},
        )
        try:
            return identifier(str(json.loads(raw)["reference_id"]))
        except (KeyError, ValueError, TypeError):
            raise ProviderError("provider_error") from None

    async def submit(self, body: dict[str, Any], key: str) -> list[str]:
        value = await self.json(
            "POST", "/v1/jobs", payload=body, headers={"Idempotency-Key": key}, submit=True
        )
        try:
            ids = [identifier(j["id"]) for j in value["jobs"]]
            if not ids:
                raise ValueError()
            return ids
        except (KeyError, TypeError, ValueError, ProviderError):
            raise ProviderError("submit_ambiguous") from None

    async def job(self, job_id: str) -> dict[str, Any]:
        return await self.json("GET", f"/v1/jobs/{identifier(job_id)}")

    async def asset(self, asset_id: str) -> tuple[bytes, str]:
        return await self.request("GET", f"/v1/assets/{identifier(asset_id)}/content")


def _mock_separation(reference: bytes, prompt: str) -> bytes:
    """What a separation edit returns: the reference's centre kept, the rest the key colour."""
    image = Image.open(io.BytesIO(reference)).convert("RGB")
    found = re.search(r"#[0-9A-Fa-f]{6}", prompt)
    key = found.group(0) if found else "#00FF00"
    keep = Image.new("L", image.size, 0)
    w, h = image.size
    ImageDraw.Draw(keep).ellipse((w // 4, h // 4, 3 * w // 4, 3 * h // 4), fill=255)
    out = Image.new("RGB", image.size, key)
    out.paste(image, (0, 0), keep)
    buffer = io.BytesIO()
    out.save(buffer, format="PNG")
    return buffer.getvalue()


class MockProvider:
    # Shared across instances: a mock submit and its asset fetch may use different ones.
    references: dict[str, bytes] = {}
    separations: dict[str, bytes] = {}

    async def action(self, action: str) -> dict[str, Any]:
        return {
            "muse4ai": "running",
            "connection": "ready",
            "message": "Chế độ thử nghiệm offline (mock).",
            "capabilities": {
                "image_from_text": True,
                "image_from_reference": True,
                "multi_reference": True,
                "async_handles": True,
                "download": True,
                "idempotency": False,
                "usage_reporting": False,
            },
        }

    async def reference(self, data: bytes, mime: str) -> str:
        reference_id = "ref-" + hashlib.sha256(data).hexdigest()
        if len(self.references) >= 64:
            self.references.pop(next(iter(self.references)))
        self.references[reference_id] = data
        return reference_id

    async def submit(self, body: dict[str, Any], key: str) -> list[str]:
        prompt = str(body["prompt"])
        digest = hashlib.sha256(prompt.encode()).hexdigest()
        white = "-white" if "#ffffff" in prompt.lower() else ""
        ids = [f"mock-{digest}{white}-{i}" for i in range(body["repeat"])]
        reference = self.references.get(str(body.get("reference_id")))
        if reference is not None and "keep only the" in prompt:
            if len(self.separations) >= 64:
                self.separations.pop(next(iter(self.separations)))
            for job_id in ids:
                self.separations[job_id] = _mock_separation(reference, prompt)
        return ids

    async def job(self, job_id: str) -> dict[str, Any]:
        return {
            "id": job_id,
            "status": "succeeded",
            "outputs": [{"asset_id": job_id, "kind": "image", "available": True}],
        }

    async def asset(self, asset_id: str) -> tuple[bytes, str]:
        if asset_id in self.separations:
            return self.separations[asset_id], "image/png"
        digest = hashlib.sha256(asset_id.encode()).digest()
        image = Image.new("RGB", (1024, 1024), "white")
        draw = ImageDraw.Draw(image)
        if "-white-" not in asset_id:
            for y in range(1024):
                draw.line((0, y, 1023, y), fill=tuple((c + y // 8) % 256 for c in digest[:3]))
        draw.rounded_rectangle((128, 128, 896, 896), radius=96, fill=tuple(digest[3:6]))
        draw.ellipse((300, 300, 724, 724), fill="white")
        draw.text((160, 160), "SYNTHETIC MOCK", fill="black", font_size=48)
        out = io.BytesIO()
        image.save(out, format="PNG")
        return out.getvalue(), "image/png"


def get_provider(settings: Settings) -> Provider:
    return MockProvider() if settings.muse_provider == "mock" else HostProvider(settings)


class MuseCapabilitiesV1(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text_to_image: bool = False
    reference_image: bool = False
    multi_reference: bool = False
    size_control: bool = False
    aspect_control: bool = False
    transparent_output: bool = False
    async_handles: bool = False
    download: bool = False
    usage_reporting: bool = False
    idempotency: bool = False
    checked_at: datetime = Field(default_factory=utcnow)
    evidence: dict[str, str | bool] = Field(default_factory=dict)


async def probe_capabilities(provider: Provider) -> MuseCapabilitiesV1:
    """Status-only probe. Unknown claims stay false; helper accepts at most four references.

    A ready connection proves authentication, not generation or reference support.
    Explicit bridge capability booleans are required, including async/download.
    No session/account details are copied into the cache.
    """
    status = await provider.action("status")
    if status.get("connection") == "needs_login":
        raise ProviderError("needs_login")
    raw = status.get("capabilities")
    caps = raw if isinstance(raw, dict) else {}
    ready = status.get("connection") == "ready"
    result = MuseCapabilitiesV1(
        text_to_image=ready and caps.get("image_from_text") is True,
        reference_image=ready and caps.get("image_from_reference") is True,
        multi_reference=ready and caps.get("multi_reference") is True,
        async_handles=ready and caps.get("async_handles") is True,
        download=ready and caps.get("download") is True,
        usage_reporting=ready and caps.get("usage_reporting") is True,
        idempotency=ready and caps.get("idempotency") is True,
        evidence={"source": "/pod/status", "ready": ready, "helper_reference_limit": "4"},
    )
    if not result.reference_image:
        result.multi_reference = False
    return result


def decode_reference_keys(value: str | None) -> list[str]:
    """Legacy single key or an internal JSON list; never client supplied URLs."""
    if not value:
        return []
    if not value.startswith("["):
        return [value]
    keys = json.loads(value)
    if (
        not isinstance(keys, list)
        or not 1 <= len(keys) <= 4
        or not all(isinstance(k, str) for k in keys)
    ):
        raise ValueError("invalid reference keys")
    return keys
