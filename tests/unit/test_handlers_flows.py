"""Tests for handler connection-error handling (non-retriable upstream failure)."""

import asyncio

from codex_proxy.server._handlers import (
    handle_chat_completions,
    handle_messages,
    handle_responses,
)


class _RaisingSession:
    async def post(self, *args, **kwargs):
        raise RuntimeError("connection refused")


class _Request:
    def __init__(self, body: dict) -> None:
        self._body = body
        self.app = {"upstream_session": _RaisingSession()}

    async def json(self) -> dict:
        return self._body


async def _fake_credentials() -> dict:
    return {"access_token": "t", "account_id": "acct-1"}


def _patch_creds(monkeypatch) -> None:
    monkeypatch.setattr("codex_proxy.server._handlers.ensure_credentials", _fake_credentials)


def test_chat_completions_connection_error_returns_502(monkeypatch) -> None:
    _patch_creds(monkeypatch)
    request = _Request(
        {"model": "gpt-5.1", "messages": [{"role": "user", "content": "hi"}], "stream": False}
    )
    resp = asyncio.run(handle_chat_completions(request))
    assert resp.status == 502


def test_messages_connection_error_returns_502(monkeypatch) -> None:
    _patch_creds(monkeypatch)
    request = _Request(
        {
            "model": "claude-sonnet-4",
            "messages": [{"role": "user", "content": [{"type": "text", "text": "hi"}]}],
            "stream": False,
        }
    )
    resp = asyncio.run(handle_messages(request))
    assert resp.status == 502


def test_responses_connection_error_returns_502(monkeypatch) -> None:
    _patch_creds(monkeypatch)
    request = _Request({"model": "gpt-5.1", "input": "hi", "stream": False})
    resp = asyncio.run(handle_responses(request))
    assert resp.status == 502
