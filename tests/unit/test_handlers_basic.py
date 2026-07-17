"""Tests for trivial handlers and the invalid-JSON error branches."""

import asyncio
import json

from codex_proxy.server._handlers import (
    handle_chat_completions,
    handle_count_tokens,
    handle_health,
    handle_messages,
    handle_models,
    handle_responses,
)


class _BadJsonRequest:
    async def json(self) -> object:
        raise json.JSONDecodeError("bad", "", 0)


def test_health_returns_ok() -> None:
    resp = asyncio.run(handle_health(None))
    assert resp.status == 200


def test_models_falls_back_to_static_without_login(monkeypatch) -> None:
    from codex_proxy.server import _handlers

    _handlers._models_cache.clear()

    async def fake_ensure() -> dict:
        raise RuntimeError("not logged in")

    monkeypatch.setattr(_handlers, "ensure_credentials", fake_ensure)
    resp = asyncio.run(handle_models(None))
    assert resp.status == 200


def test_count_tokens_estimates_from_body() -> None:
    class _Req:
        async def json(self) -> object:
            return {"messages": [{"role": "user", "content": "hello world"}]}

    resp = asyncio.run(handle_count_tokens(_Req()))
    assert resp.status == 200


def test_count_tokens_rejects_invalid_json() -> None:
    resp = asyncio.run(handle_count_tokens(_BadJsonRequest()))
    assert resp.status == 400


def test_chat_completions_rejects_invalid_json() -> None:
    resp = asyncio.run(handle_chat_completions(_BadJsonRequest()))
    assert resp.status == 400


def test_messages_rejects_invalid_json() -> None:
    resp = asyncio.run(handle_messages(_BadJsonRequest()))
    assert resp.status == 400


def test_responses_rejects_invalid_json() -> None:
    resp = asyncio.run(handle_responses(_BadJsonRequest()))
    assert resp.status == 400
