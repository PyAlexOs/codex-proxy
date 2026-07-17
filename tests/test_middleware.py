"""Tests for the API-key authentication middleware."""

import asyncio

from codex_proxy.server import _middleware
from codex_proxy.server._middleware import api_key_middleware


class _Req:
    def __init__(self, path: str, headers: dict[str, str] | None = None) -> None:
        self.path = path
        self.headers = headers or {}


async def _ok_handler(request: object) -> str:
    return "passed"


def _run(req: _Req):
    return asyncio.run(api_key_middleware(req, _ok_handler))


def test_passes_through_when_no_api_key_configured(monkeypatch) -> None:
    monkeypatch.setattr(_middleware, "_API_KEY", None)
    assert _run(_Req("/v1/chat/completions")) == "passed"


def test_public_path_skips_auth(monkeypatch) -> None:
    monkeypatch.setattr(_middleware, "_API_KEY", "secret")
    assert _run(_Req("/health")) == "passed"


def test_accepts_bearer_token(monkeypatch) -> None:
    monkeypatch.setattr(_middleware, "_API_KEY", "secret")
    req = _Req("/v1/models", {"Authorization": "Bearer secret"})
    assert _run(req) == "passed"


def test_accepts_x_api_key(monkeypatch) -> None:
    monkeypatch.setattr(_middleware, "_API_KEY", "secret")
    req = _Req("/v1/models", {"X-API-Key": "secret"})
    assert _run(req) == "passed"


def test_rejects_missing_or_wrong_key(monkeypatch) -> None:
    monkeypatch.setattr(_middleware, "_API_KEY", "secret")
    assert _run(_Req("/v1/models")).status == 401
    assert _run(_Req("/v1/models", {"Authorization": "Bearer nope"})).status == 401
