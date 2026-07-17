"""Error-payload builders and downstream SSE error writers."""

import json
from typing import Any

from aiohttp import web

from codex_proxy.server._streaming import _ensure_stream_prepared


def _build_error_payload(
    message: str, error_type: str, detail: str | None = None
) -> dict[str, Any]:
    """Build a standard OpenAI-style error payload."""
    error: dict[str, Any] = {"message": message, "type": error_type}
    if detail:
        error["detail"] = detail
    return {"error": error}


def _build_anthropic_error_payload(
    message: str, error_type: str, detail: str | None = None
) -> dict[str, Any]:
    """Build an Anthropic-style error payload."""
    error: dict[str, Any] = {"message": message, "type": error_type}
    if detail:
        error["detail"] = detail
    return {"type": "error", "error": error}


async def _write_chat_stream_error(
    request: web.Request,
    response: web.StreamResponse,
    message: str,
    error_type: str,
    detail: str | None = None,
) -> web.StreamResponse:
    """Write a downstream chat-completions SSE error and terminate the stream."""
    payload = _build_error_payload(message, error_type, detail)
    await _ensure_stream_prepared(response, request)
    await response.write(f"data: {json.dumps(payload)}\n\n".encode())
    await response.write(b"data: [DONE]\n\n")
    return response


async def _write_responses_stream_error(
    request: web.Request,
    response: web.StreamResponse,
    message: str,
    error_type: str,
    detail: str | None = None,
) -> web.StreamResponse:
    """Write a downstream Responses-API SSE error and terminate the stream."""
    payload: dict[str, Any] = {
        "type": "error",
        "error": {
            "message": message,
            "type": error_type,
        },
    }
    if detail:
        payload["error"]["detail"] = detail
    await _ensure_stream_prepared(response, request)
    await response.write(f"data: {json.dumps(payload)}\n\n".encode())
    await response.write(b"data: [DONE]\n\n")
    return response
