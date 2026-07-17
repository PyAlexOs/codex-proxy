"""Stateful translators from Responses API SSE events to OpenAI/Anthropic streams."""

import json
import uuid
from collections.abc import Callable
from typing import Any, Final

from codex_proxy.translator._ids import (
    _CHAT_COMPLETION_ID_HEX_LENGTH,
    _MESSAGE_ID_HEX_LENGTH,
    _normalize_tool_call_id,
    _tool_call_id_to_anthropic,
)
from codex_proxy.translator._sse import _format_anthropic_sse, format_sse, make_chunk


class ResponseStreamTranslator:
    """Convert Responses API SSE events into OpenAI Chat Completions SSE chunks."""

    def __init__(self, model: str) -> None:
        self.model = model
        self.chunk_id = f"chatcmpl-{uuid.uuid4().hex[:_CHAT_COMPLETION_ID_HEX_LENGTH]}"
        self.sent_role = False
        self.tool_call_index = -1
        # Track function_call item IDs to assign sequential indices
        self._fc_items: dict[str, int] = {}

    def translate_event(self, event_type: str, event_data: dict[str, Any]) -> list[str]:
        """Translate a single Responses API event into SSE lines.

        Returns a list of SSE-formatted strings (may be empty).
        """
        handler = _EVENT_HANDLERS.get(event_type)
        if handler:
            return handler(self, event_data)
        return []

    def _on_output_item_added(self, data: dict[str, Any]) -> list[str]:
        item = data.get("item", {})
        item_type = item.get("type", "")

        if item_type == "message":
            if not self.sent_role:
                self.sent_role = True
                chunk = make_chunk(self.chunk_id, self.model, {"role": "assistant", "content": ""})
                return [format_sse(json.dumps(chunk))]

        elif item_type == "function_call":
            self.tool_call_index += 1
            idx = self.tool_call_index
            item_id = item.get("id", "")
            self._fc_items[item_id] = idx
            call_id = _normalize_tool_call_id(item.get("call_id", item_id))
            delta = {
                "tool_calls": [
                    {
                        "index": idx,
                        "id": call_id,
                        "type": "function",
                        "function": {"name": item.get("name", ""), "arguments": ""},
                    }
                ]
            }
            chunk = make_chunk(self.chunk_id, self.model, delta)
            return [format_sse(json.dumps(chunk))]

        return []

    def _on_text_delta(self, data: dict[str, Any]) -> list[str]:
        delta_text = data.get("delta", "")
        if not delta_text:
            return []
        if not self.sent_role:
            self.sent_role = True
        chunk = make_chunk(self.chunk_id, self.model, {"content": delta_text})
        return [format_sse(json.dumps(chunk))]

    def _on_function_args_delta(self, data: dict[str, Any]) -> list[str]:
        delta_text = data.get("delta", "")
        if not delta_text:
            return []
        item_id = data.get("item_id", "")
        idx = self._fc_items.get(item_id, self.tool_call_index)
        delta = {
            "tool_calls": [
                {
                    "index": idx,
                    "function": {"arguments": delta_text},
                }
            ]
        }
        chunk = make_chunk(self.chunk_id, self.model, delta)
        return [format_sse(json.dumps(chunk))]

    def _on_completed(self, data: dict[str, Any]) -> list[str]:
        response = data.get("response", {})
        usage_data = response.get("usage", {})

        status = response.get("status", "completed")
        finish_reason = "stop"
        if status == "incomplete":
            finish_reason = "length"
        if self.tool_call_index >= 0:
            finish_reason = "tool_calls"

        usage = None
        if usage_data:
            input_details = usage_data.get("input_tokens_details", {})
            usage = {
                "prompt_tokens": usage_data.get("input_tokens", 0),
                "completion_tokens": usage_data.get("output_tokens", 0),
                "total_tokens": usage_data.get("total_tokens", 0),
                "prompt_tokens_details": {
                    "cached_tokens": input_details.get("cached_tokens", 0),
                },
            }

        chunk = make_chunk(self.chunk_id, self.model, {}, finish_reason, usage)
        lines = [format_sse(json.dumps(chunk))]
        lines.append(format_sse("[DONE]"))
        return lines

    def _on_error(self, data: dict[str, Any]) -> list[str]:
        chunk = make_chunk(self.chunk_id, self.model, {}, "stop")
        chunk["error"] = data
        return [format_sse(json.dumps(chunk)), format_sse("[DONE]")]


_EVENT_HANDLERS: Final[
    dict[str, Callable[[ResponseStreamTranslator, dict[str, Any]], list[str]]]
] = {
    "response.output_item.added": ResponseStreamTranslator._on_output_item_added,
    "response.output_text.delta": ResponseStreamTranslator._on_text_delta,
    "response.content_part.delta": ResponseStreamTranslator._on_text_delta,
    "response.function_call_arguments.delta": ResponseStreamTranslator._on_function_args_delta,
    "response.completed": ResponseStreamTranslator._on_completed,
    "error": ResponseStreamTranslator._on_error,
    "response.failed": ResponseStreamTranslator._on_error,
}


class AnthropicStreamTranslator:
    """Translate Responses SSE events into Anthropic Messages SSE events."""

    def __init__(self, model: str) -> None:
        self.model = model
        self.message_id = f"msg_{uuid.uuid4().hex[:_MESSAGE_ID_HEX_LENGTH]}"
        self.started = False
        self.closed = False
        self.current_block_index: int | None = None
        self.current_block_type: str | None = None
        self.current_item_id: str | None = None
        self.current_stop_reason = "end_turn"
        self.usage = {"input_tokens": 0, "output_tokens": 0}
        self.content: list[dict[str, Any]] = []
        self._tool_call_by_item_id: dict[str, str] = {}
        self._tool_input_buffers: dict[str, str] = {}

    def translate_event(self, event_type: str, event_data: dict[str, Any]) -> list[str]:
        handler = _ANTHROPIC_EVENT_HANDLERS.get(event_type)
        if handler:
            return handler(self, event_data)
        return []

    def build_response(self) -> dict[str, Any]:
        return {
            "id": self.message_id,
            "type": "message",
            "role": "assistant",
            "model": self.model,
            "content": self.content or [{"type": "text", "text": ""}],
            "stop_reason": self.current_stop_reason,
            "stop_sequence": None,
            "usage": dict(self.usage),
        }

    def _ensure_started(self) -> list[str]:
        if self.started:
            return []
        self.started = True
        return [
            _format_anthropic_sse(
                "message_start",
                {
                    "type": "message_start",
                    "message": {
                        "id": self.message_id,
                        "type": "message",
                        "role": "assistant",
                        "model": self.model,
                        "content": [],
                        "stop_reason": None,
                        "stop_sequence": None,
                        "usage": {"input_tokens": 0, "output_tokens": 0},
                    },
                },
            )
        ]

    def _close_current_block(self) -> list[str]:
        if self.current_block_index is None:
            return []
        index = self.current_block_index
        self.current_block_index = None
        self.current_block_type = None
        self.current_item_id = None
        return [
            _format_anthropic_sse(
                "content_block_stop",
                {"type": "content_block_stop", "index": index},
            )
        ]

    def _start_text_block(self) -> list[str]:
        if self.current_block_type == "text":
            return []
        lines = self._ensure_started()
        lines.extend(self._close_current_block())
        self.current_block_index = len(self.content)
        self.current_block_type = "text"
        self.current_item_id = None
        self.content.append({"type": "text", "text": ""})
        lines.append(
            _format_anthropic_sse(
                "content_block_start",
                {
                    "type": "content_block_start",
                    "index": self.current_block_index,
                    "content_block": {"type": "text", "text": ""},
                },
            )
        )
        return lines

    def _start_tool_block(self, item: dict[str, Any]) -> list[str]:
        lines = self._ensure_started()
        lines.extend(self._close_current_block())
        item_id = item.get("id", "")
        tool_id = _tool_call_id_to_anthropic(item.get("call_id", item_id))
        self._tool_call_by_item_id[item_id] = tool_id
        self._tool_input_buffers[item_id] = ""
        self.current_stop_reason = "tool_use"
        self.current_block_index = len(self.content)
        self.current_block_type = "tool_use"
        self.current_item_id = item_id
        self.content.append(
            {
                "type": "tool_use",
                "id": tool_id,
                "name": item.get("name", ""),
                "input": {},
            }
        )
        lines.append(
            _format_anthropic_sse(
                "content_block_start",
                {
                    "type": "content_block_start",
                    "index": self.current_block_index,
                    "content_block": dict(self.content[self.current_block_index]),
                },
            )
        )
        return lines

    def _on_output_item_added(self, data: dict[str, Any]) -> list[str]:
        item = data.get("item", {})
        item_type = item.get("type")
        if item_type == "message":
            return self._ensure_started()
        if item_type == "function_call":
            return self._start_tool_block(item)
        return []

    def _on_text_delta(self, data: dict[str, Any]) -> list[str]:
        delta_text = data.get("delta", "")
        if not delta_text:
            return []
        lines = self._start_text_block()
        assert self.current_block_index is not None
        self.content[self.current_block_index]["text"] += delta_text
        lines.append(
            _format_anthropic_sse(
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": self.current_block_index,
                    "delta": {"type": "text_delta", "text": delta_text},
                },
            )
        )
        return lines

    def _on_function_args_delta(self, data: dict[str, Any]) -> list[str]:
        item_id = data.get("item_id", "")
        delta_text = data.get("delta", "")
        if not item_id or not delta_text:
            return []
        index = self.current_block_index
        if item_id != self.current_item_id:
            index = next(
                (
                    idx
                    for idx, block in enumerate(self.content)
                    if block.get("type") == "tool_use"
                    and block.get("id") == self._tool_call_by_item_id.get(item_id)
                ),
                None,
            )
        if index is None:
            return []
        self._tool_input_buffers[item_id] = self._tool_input_buffers.get(item_id, "") + delta_text
        try:
            self.content[index]["input"] = json.loads(self._tool_input_buffers[item_id])
        except json.JSONDecodeError:
            pass
        return [
            _format_anthropic_sse(
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": index,
                    "delta": {"type": "input_json_delta", "partial_json": delta_text},
                },
            )
        ]

    def _on_completed(self, data: dict[str, Any]) -> list[str]:
        response = data.get("response", {})
        usage = response.get("usage") if isinstance(response.get("usage"), dict) else {}
        incomplete = (
            response.get("incomplete_details")
            if isinstance(response.get("incomplete_details"), dict)
            else {}
        )
        reason = incomplete.get("reason")
        if reason in {"max_tokens", "max_output_tokens"} or response.get("status") == "incomplete":
            self.current_stop_reason = "max_tokens"
        elif reason == "model_context_window_exceeded":
            self.current_stop_reason = "model_context_window_exceeded"

        self.usage = {
            "input_tokens": usage.get("input_tokens", 0),
            "output_tokens": usage.get("output_tokens", 0),
        }
        lines = self._ensure_started()
        lines.extend(self._close_current_block())
        lines.append(
            _format_anthropic_sse(
                "message_delta",
                {
                    "type": "message_delta",
                    "delta": {
                        "stop_reason": self.current_stop_reason,
                        "stop_sequence": None,
                    },
                    "usage": dict(self.usage),
                },
            )
        )
        lines.append(_format_anthropic_sse("message_stop", {"type": "message_stop"}))
        self.closed = True
        return lines

    def _on_error(self, data: dict[str, Any]) -> list[str]:
        payload = data.get("error", data)
        return [
            _format_anthropic_sse(
                "error",
                {
                    "type": "error",
                    "error": (payload if isinstance(payload, dict) else {"message": str(payload)}),
                },
            )
        ]


_ANTHROPIC_EVENT_HANDLERS: Final[
    dict[str, Callable[[AnthropicStreamTranslator, dict[str, Any]], list[str]]]
] = {
    "response.output_item.added": AnthropicStreamTranslator._on_output_item_added,
    "response.output_text.delta": AnthropicStreamTranslator._on_text_delta,
    "response.content_part.delta": AnthropicStreamTranslator._on_text_delta,
    "response.function_call_arguments.delta": AnthropicStreamTranslator._on_function_args_delta,
    "response.completed": AnthropicStreamTranslator._on_completed,
    "error": AnthropicStreamTranslator._on_error,
    "response.failed": AnthropicStreamTranslator._on_error,
}
