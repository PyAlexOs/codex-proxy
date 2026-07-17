"""Tests for live model fetching, caching, and fallback."""

import asyncio

from codex_proxy.config import CODEX_MODELS
from codex_proxy.models import parse_models_payload
from codex_proxy.server import _handlers


def _reset_cache(monkeypatch) -> None:
    _handlers._models_cache.clear()


class _FakeModelsResponse:
    status_code = 200

    def json(self) -> dict:
        return {"models": [{"slug": "gpt-5.6-sol"}, {"slug": "gpt-5.4"}, {"bad": 1}]}


class _FakeSession:
    def __init__(self) -> None:
        self.calls = 0

    async def get(self, url: str, headers: dict, timeout: int) -> _FakeModelsResponse:
        self.calls += 1
        return _FakeModelsResponse()


class _FakeRequest:
    def __init__(self, session: _FakeSession) -> None:
        self.app = {"upstream_session": session}


def test_parse_models_payload_maps_slugs() -> None:
    parsed = parse_models_payload({"models": [{"slug": "a"}, {"nope": 1}, {"slug": "b"}]})
    assert parsed == [
        {"id": "a", "object": "model", "owned_by": "openai"},
        {"id": "b", "object": "model", "owned_by": "openai"},
    ]


def test_parse_models_payload_returns_none_when_empty_or_invalid() -> None:
    assert parse_models_payload({"models": []}) is None
    assert parse_models_payload({"models": "nope"}) is None
    assert parse_models_payload("nope") is None


def test_handle_models_serves_and_caches(monkeypatch) -> None:
    _reset_cache(monkeypatch)

    async def fake_ensure() -> dict:
        return {"access_token": "t", "account_id": "acct-1"}

    monkeypatch.setattr(_handlers, "ensure_credentials", fake_ensure)
    session = _FakeSession()
    request = _FakeRequest(session)

    resp = asyncio.run(_handlers.handle_models(request))
    assert resp.status == 200

    # Second call must hit the cache, not the upstream session again.
    asyncio.run(_handlers.handle_models(request))
    assert session.calls == 1


def test_handle_models_falls_back_when_not_logged_in(monkeypatch) -> None:
    _reset_cache(monkeypatch)

    async def fake_ensure() -> dict:
        raise RuntimeError("not logged in")

    monkeypatch.setattr(_handlers, "ensure_credentials", fake_ensure)

    class _NoSessionRequest:
        app: dict = {}

    data = asyncio.run(_handlers._get_models(_NoSessionRequest()))
    assert data == CODEX_MODELS


def test_get_models_returns_mapped_live_ids(monkeypatch) -> None:
    _reset_cache(monkeypatch)

    async def fake_ensure() -> dict:
        return {"access_token": "t", "account_id": "acct-1"}

    monkeypatch.setattr(_handlers, "ensure_credentials", fake_ensure)
    data = asyncio.run(_handlers._get_models(_FakeRequest(_FakeSession())))
    assert data == [
        {"id": "gpt-5.6-sol", "object": "model", "owned_by": "openai"},
        {"id": "gpt-5.4", "object": "model", "owned_by": "openai"},
    ]
