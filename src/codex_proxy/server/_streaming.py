"""SSE response helpers and non-streaming chat-completion aggregation."""

import time
from typing import Any

from aiohttp import web


def _make_stream_response() -> web.StreamResponse:
    """Build a standard SSE response for downstream clients."""
    response = web.StreamResponse()
    response.content_type = "text/event-stream"
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Connection"] = "keep-alive"
    response.headers["X-Accel-Buffering"] = "no"
    return response


async def _ensure_stream_prepared(
    response: web.StreamResponse, request: web.Request
) -> web.StreamResponse:
    """Prepare an SSE response exactly once."""
    if not response.prepared:
        await response.prepare(request)
    return response


def _parse_sse_data_line(line: str) -> str | None:
    """Extract payload from one SSE `data:` line."""
    stripped = line.strip()
    if not stripped.startswith("data: "):
        return None
    return stripped[6:]


def _merge_tool_call_delta(
    tool_calls_by_index: dict[int, dict[str, Any]], delta_calls: Any
) -> None:
    """Merge streamed tool_call deltas into indexed tool call state."""
    if not isinstance(delta_calls, list):
        return

    for call in delta_calls:
        if not isinstance(call, dict):
            continue
        index = call.get("index")
        if not isinstance(index, int):
            continue

        state = tool_calls_by_index.setdefault(
            index,
            {
                "id": "",
                "type": "function",
                "function": {"name": "", "arguments": ""},
            },
        )

        call_id = call.get("id")
        if isinstance(call_id, str) and call_id:
            state["id"] = call_id

        call_type = call.get("type")
        if isinstance(call_type, str) and call_type:
            state["type"] = call_type

        fn_delta = call.get("function")
        if not isinstance(fn_delta, dict):
            continue

        fn_state = state["function"]
        fn_name = fn_delta.get("name")
        if isinstance(fn_name, str) and fn_name:
            fn_state["name"] = fn_name

        fn_args = fn_delta.get("arguments")
        if isinstance(fn_args, str) and fn_args:
            fn_state["arguments"] = f"{fn_state['arguments']}{fn_args}"


def _aggregate_nonstream_chat_completion(chunks: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Build one OpenAI Chat Completions JSON response from streaming chunks."""
    if not chunks:
        return None

    response_id: str | None = None
    model: str | None = None
    created: int | None = None
    usage: dict[str, Any] | None = None
    role: str | None = None
    finish_reason: str | None = None
    content_parts: list[str] = []
    tool_calls_by_index: dict[int, dict[str, Any]] = {}

    for chunk in chunks:
        if response_id is None:
            chunk_id = chunk.get("id")
            if isinstance(chunk_id, str) and chunk_id:
                response_id = chunk_id

        if model is None:
            chunk_model = chunk.get("model")
            if isinstance(chunk_model, str) and chunk_model:
                model = chunk_model

        if created is None:
            chunk_created = chunk.get("created")
            if isinstance(chunk_created, int):
                created = chunk_created

        chunk_usage = chunk.get("usage")
        if isinstance(chunk_usage, dict):
            usage = chunk_usage

        choices = chunk.get("choices")
        if not isinstance(choices, list) or not choices:
            continue

        choice0 = choices[0]
        if not isinstance(choice0, dict):
            continue

        chunk_finish_reason = choice0.get("finish_reason")
        if isinstance(chunk_finish_reason, str):
            finish_reason = chunk_finish_reason

        delta = choice0.get("delta")
        if not isinstance(delta, dict):
            continue

        delta_role = delta.get("role")
        if isinstance(delta_role, str) and delta_role:
            role = delta_role

        delta_content = delta.get("content")
        if isinstance(delta_content, str):
            content_parts.append(delta_content)

        _merge_tool_call_delta(tool_calls_by_index, delta.get("tool_calls"))

    tool_calls: list[dict[str, Any]] = []
    for index in sorted(tool_calls_by_index):
        state = tool_calls_by_index[index]
        fn_state = state["function"]
        tool_calls.append(
            {
                "id": state["id"] or f"call_{index}",
                "type": state["type"] or "function",
                "function": {
                    "name": fn_state["name"] or "",
                    "arguments": fn_state["arguments"] or "",
                },
            }
        )

    content = "".join(content_parts)
    message: dict[str, Any] = {"role": role or "assistant"}
    if tool_calls:
        message["content"] = content or None
        message["tool_calls"] = tool_calls
        if finish_reason is None:
            finish_reason = "tool_calls"
    else:
        message["content"] = content
        if finish_reason is None:
            finish_reason = "stop"

    completion: dict[str, Any] = {
        "id": response_id or "chatcmpl-proxy",
        "object": "chat.completion",
        "created": created if created is not None else int(time.time()),
        "model": model or "",
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": finish_reason,
            }
        ],
    }
    if usage is not None:
        completion["usage"] = usage
    return completion
