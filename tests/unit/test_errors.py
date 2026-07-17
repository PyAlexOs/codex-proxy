"""Tests for error-payload builders and SSE error writers."""

import asyncio

from codex_proxy.server._errors import (
    _build_anthropic_error_payload,
    _build_error_payload,
    _write_chat_stream_error,
    _write_responses_stream_error,
)


class _FakeStreamResponse:
    def __init__(self) -> None:
        self.prepared = False
        self.writes: list[bytes] = []

    async def prepare(self, request: object) -> None:
        self.prepared = True

    async def write(self, data: bytes) -> None:
        self.writes.append(data)


def test_build_error_payload() -> None:
    assert _build_error_payload("m", "t") == {"error": {"message": "m", "type": "t"}}
    assert _build_error_payload("m", "t", "detail")["error"]["detail"] == "detail"


def test_build_anthropic_error_payload() -> None:
    payload = _build_anthropic_error_payload("m", "t", "detail")
    assert payload["type"] == "error"
    assert payload["error"] == {"message": "m", "type": "t", "detail": "detail"}


def test_write_chat_stream_error_emits_error_and_done() -> None:
    response = _FakeStreamResponse()
    asyncio.run(_write_chat_stream_error(None, response, "boom", "connection_error"))
    body = b"".join(response.writes).decode()
    assert '"type": "connection_error"' in body
    assert "boom" in body
    assert "data: [DONE]" in body


def test_write_responses_stream_error_includes_detail() -> None:
    response = _FakeStreamResponse()
    asyncio.run(_write_responses_stream_error(None, response, "boom", "connection_error", "why"))
    body = b"".join(response.writes).decode()
    assert '"type": "error"' in body
    assert '"detail": "why"' in body
    assert "data: [DONE]" in body
