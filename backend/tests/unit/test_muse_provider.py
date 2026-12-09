import httpx
import pytest

from app.core.settings import Settings
from app.imagegen.provider import HostProvider, ProviderError, validate_image


def provider(tmp_path, handler):
    token = tmp_path / "token"
    token.write_text("a" * 64)
    return HostProvider(
        Settings(muse_host_url="http://127.0.0.1:47830", muse_host_token_file=token),
        httpx.MockTransport(handler),
    )


@pytest.mark.parametrize(
    "status,code,expected",
    [
        (401, "invalid_api_key", "needs_login"),
        (429, "quota", "quota_limited"),
        (422, "content_refused", "content_refused"),
        (500, "internal", "submit_ambiguous"),
        (409, "conflict", "submit_ambiguous"),
        (302, "", "submit_ambiguous"),
    ],
)
async def test_submit_errors(tmp_path, status, code, expected):
    client = provider(tmp_path, lambda r: httpx.Response(status, json={"code": code}))
    with pytest.raises(ProviderError) as caught:
        await client.submit({"kind": "image"}, "id")
    assert caught.value.code == expected
    assert not caught.value.retryable


@pytest.mark.parametrize("result", [{}, {"jobs": []}, {"jobs": [{"id": "../../other"}]}])
async def test_accepted_without_valid_ids_is_ambiguous(tmp_path, result):
    client = provider(tmp_path, lambda r: httpx.Response(202, json=result))
    with pytest.raises(ProviderError, match="Chưa rõ"):
        await client.submit({"kind": "image"}, "id")


async def test_timeout_never_retries_submit(tmp_path):
    calls = []

    def handler(request):
        calls.append(request)
        raise httpx.ReadTimeout("not logged", request=request)

    with pytest.raises(ProviderError) as caught:
        await provider(tmp_path, handler).submit({"kind": "image"}, "generation-id")
    assert caught.value.code == "submit_ambiguous"
    assert len(calls) == 1


async def test_fixed_host_auth_and_idempotency(tmp_path):
    def handler(request):
        assert request.url.host == "127.0.0.1"
        assert request.headers["authorization"] == "Bearer " + "a" * 64
        assert request.headers["idempotency-key"] == "generation-id"
        return httpx.Response(202, json={"jobs": [{"id": "job-1"}]})

    assert await provider(tmp_path, handler).submit({"kind": "image"}, "generation-id") == ["job-1"]


@pytest.mark.parametrize(
    "url",
    [
        "https://muse.ai",
        "http://evil.invalid",
        "http://localhost/path",
        "http://user@localhost",
        "http://localhost?url=other",
    ],
)
def test_helper_url_restricted(url):
    with pytest.raises(ValueError):
        HostProvider(Settings(muse_host_url=url))


def test_reference_must_be_real_image():
    with pytest.raises(ValueError):
        validate_image(b"not an image", "image/png")


async def test_only_explicit_bridge_unreachable_can_retry_submit(tmp_path):
    client = provider(tmp_path, lambda r: httpx.Response(503, json={"code": "bridge_unreachable"}))
    with pytest.raises(ProviderError) as caught:
        await client.submit({"kind": "image"}, "id")
    assert caught.value.code == "bridge_unreachable"
    assert caught.value.retryable


@pytest.mark.parametrize(
    "status,body",
    [
        (401, b"unauthorized"),
        (429, b"throttled"),
        (400, b"bad request"),
        (502, b"proxy error"),
        (504, b"timeout"),
        (503, b'{"code":"bridge_unavailable"}'),
        (400, b'{"code":"unknown_helper_error"}'),
    ],
)
async def test_non_muse_problem_submit_response_is_ambiguous(tmp_path, status, body):
    client = provider(tmp_path, lambda r: httpx.Response(status, content=body))
    with pytest.raises(ProviderError) as caught:
        await client.submit({"kind": "image"}, "id")
    assert caught.value.code == "submit_ambiguous"
    assert not caught.value.retryable


async def test_connect_error_is_definite_pre_send_failure(tmp_path):
    def disconnected(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(ProviderError) as caught:
        await provider(tmp_path, disconnected).submit({"kind": "image"}, "id")
    assert caught.value.code == "bridge_unreachable"
    assert caught.value.retryable
