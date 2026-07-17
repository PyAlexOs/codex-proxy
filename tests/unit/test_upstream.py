"""Tests for upstream request helpers (headers, retry predicates, body read)."""

import asyncio

from curl_cffi.requests.exceptions import RequestException

from codex_proxy.server._upstream import (
    _build_upstream_headers,
    _is_retriable_upstream_error,
    _is_retriable_upstream_event,
    _read_upstream_text,
    _should_retry_upstream_error,
)


def test_is_retriable_upstream_error_by_code() -> None:
    exc = RequestException("boom")
    exc.code = 35
    assert _is_retriable_upstream_error(exc) is True


def test_is_retriable_upstream_error_by_message() -> None:
    assert _is_retriable_upstream_error(Exception("Connection reset by peer")) is True
    assert _is_retriable_upstream_error(Exception("recv failure: broken")) is True
    assert _is_retriable_upstream_error(Exception("totally fatal")) is False


def test_should_retry_upstream_error() -> None:
    exc = Exception("recv failure")
    assert _should_retry_upstream_error(exc, attempt=1, sent_to_client=False) is True
    assert _should_retry_upstream_error(exc, attempt=1, sent_to_client=True) is False
    assert _should_retry_upstream_error(exc, attempt=2, sent_to_client=False) is False


def test_is_retriable_upstream_event() -> None:
    assert _is_retriable_upstream_event("message", {}) is False
    assert _is_retriable_upstream_event("error", {"msg": "please retry"}) is True
    assert _is_retriable_upstream_event("response.failed", {"msg": "fatal error"}) is False


def test_read_upstream_text_joins_chunks() -> None:
    class _Upstream:
        async def aiter_content(self):
            yield b"ab"
            yield "cd"

    assert asyncio.run(_read_upstream_text(_Upstream())) == "abcd"


def test_read_upstream_text_falls_back_to_text_attr() -> None:
    class _Upstream:
        text = b"fallback body"

        async def aiter_content(self):
            raise RuntimeError("stream broke")
            yield  # pragma: no cover

    assert asyncio.run(_read_upstream_text(_Upstream())) == "fallback body"


def test_build_upstream_headers_uses_account_id() -> None:
    headers = _build_upstream_headers(
        {"access_token": "tok", "account_id": "acct-1"}, accept="application/json"
    )
    assert headers["Authorization"] == "Bearer tok"
    assert headers["chatgpt-account-id"] == "acct-1"
    assert headers["Accept"] == "application/json"
