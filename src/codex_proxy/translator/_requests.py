"""Convert OpenAI Chat Completions and Anthropic Messages payloads into Responses bodies."""

import json
import logging
from typing import Any, Final

from codex_proxy.translator._content import (
    _anthropic_part_to_assistant_content,
    _anthropic_part_to_input_content,
    _as_content_blocks,
    _extract_anthropic_system_text,
    _extract_text,
    _extract_tool_result_output,
    _to_input_content,
)
from codex_proxy.translator._ids import _normalize_tool_call_id
from codex_proxy.translator._models import _normalize_model_name, _normalize_tool_strict

log = logging.getLogger(__name__)

# Parameters that the Codex/Responses API does not support.
# We log a warning when clients send these so failures are traceable.
_UNSUPPORTED_PARAMS: Final = {
    "temperature",
    "top_p",
    "frequency_penalty",
    "presence_penalty",
    "max_tokens",
    "max_completion_tokens",
    "stop",
    "logprobs",
    "top_logprobs",
    "seed",
    "n",
    "stream_options",
    "user",
    "modalities",
    "audio",
    "prediction",
    "service_tier",
}


def chat_to_responses(request: dict[str, Any]) -> dict[str, Any]:
    """Convert a Chat Completions request to a Responses API request body.

    Input: standard OpenAI /v1/chat/completions request
    Output: ChatGPT /backend-api/responses request body
    """
    dropped = _UNSUPPORTED_PARAMS & request.keys()
    if dropped:
        log.warning("Dropping unsupported parameters: %s", ", ".join(sorted(dropped)))

    messages = request.get("messages", [])
    system_parts: list[str] = []
    input_items: list[dict[str, Any]] = []

    for msg in messages:
        role = msg.get("role", "")
        content = msg.get("content", "")

        if role == "system":
            text = _extract_text(content)
            if text:
                system_parts.append(text)

        elif role == "user":
            input_items.append(
                {
                    "role": "user",
                    "content": _to_input_content(content),
                }
            )

        elif role == "assistant":
            tool_calls = msg.get("tool_calls")
            # Preserve text content even when tool_calls coexist.
            text = _extract_text(content)
            if text:
                input_items.append(
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": text}],
                    }
                )
            if tool_calls:
                for tc in tool_calls:
                    fn = tc.get("function", {})
                    call_id = _normalize_tool_call_id(tc.get("id", ""))
                    input_items.append(
                        {
                            "type": "function_call",
                            "id": call_id,
                            "call_id": call_id,
                            "name": fn.get("name", ""),
                            "arguments": fn.get("arguments", ""),
                        }
                    )

        elif role == "tool":
            call_id = _normalize_tool_call_id(msg.get("tool_call_id", ""))
            input_items.append(
                {
                    "type": "function_call_output",
                    "call_id": call_id,
                    "output": _extract_text(content),
                }
            )

    # Strip provider prefix (e.g. "vllm/gpt-5.1" → "gpt-5.1")
    model = _normalize_model_name(request.get("model"), default="gpt-5.1")

    instructions = "\n\n".join(system_parts) if system_parts else "You are a helpful assistant."

    body: dict[str, Any] = {
        "model": model,
        "stream": True,
        "store": False,
        "instructions": instructions,
        "input": input_items,
        "include": ["reasoning.encrypted_content"],
    }

    reasoning_effort = request.get("reasoning_effort")
    if isinstance(reasoning_effort, str) and reasoning_effort:
        body["reasoning"] = {"effort": reasoning_effort}

    # The Responses API groups verbosity and structured-output schema under `text`.
    text_options: dict[str, Any] = {}
    verbosity = request.get("verbosity")
    if isinstance(verbosity, str) and verbosity:
        text_options["verbosity"] = verbosity
    response_format = _convert_response_format(request.get("response_format"))
    if response_format is not None:
        text_options["format"] = response_format
    if text_options:
        body["text"] = text_options

    if request.get("tools"):
        body["tools"] = _convert_tools(request["tools"])
        body["tool_choice"] = request.get("tool_choice", "auto")
        body["parallel_tool_calls"] = request.get("parallel_tool_calls", True)

    return body


def anthropic_messages_to_responses(request: dict[str, Any]) -> dict[str, Any]:
    """Convert Anthropic Messages payloads into ChatGPT Responses payloads."""
    system = request.get("system")
    messages = request.get("messages", [])
    model = _normalize_model_name(request.get("model"), default="gpt-5.4")
    input_items: list[dict[str, Any]] = []

    def flush_user_content(content: list[dict[str, Any]]) -> None:
        if content:
            input_items.append({"role": "user", "content": list(content)})
            content.clear()

    def flush_assistant_content(content: list[dict[str, Any]]) -> None:
        if content:
            input_items.append(
                {
                    "type": "message",
                    "role": "assistant",
                    "content": list(content),
                }
            )
            content.clear()

    for msg in messages:
        if not isinstance(msg, dict):
            continue

        role = msg.get("role", "")
        content = msg.get("content", [])

        if role == "user":
            text_or_media: list[dict[str, Any]] = []
            for part in _as_content_blocks(content):
                part_type = part.get("type")
                if part_type == "tool_result":
                    flush_user_content(text_or_media)
                    call_id = _normalize_tool_call_id(part.get("tool_use_id", ""))
                    input_items.append(
                        {
                            "type": "function_call_output",
                            "call_id": call_id,
                            "output": _extract_tool_result_output(part.get("content")),
                        }
                    )
                    continue

                normalized_part = _anthropic_part_to_input_content(part)
                if normalized_part is not None:
                    text_or_media.append(normalized_part)

            flush_user_content(text_or_media)

        elif role == "assistant":
            assistant_text: list[dict[str, Any]] = []
            for part in _as_content_blocks(content):
                part_type = part.get("type")
                if part_type == "tool_use":
                    flush_assistant_content(assistant_text)
                    call_id = _normalize_tool_call_id(part.get("id", ""))
                    input_items.append(
                        {
                            "type": "function_call",
                            "id": call_id,
                            "call_id": call_id,
                            "name": part.get("name", ""),
                            "arguments": json.dumps(part.get("input", {}), ensure_ascii=False),
                        }
                    )
                    continue
                if part_type == "thinking":
                    text = part.get("thinking", "")
                    if text:
                        assistant_text.append({"type": "output_text", "text": text})
                    continue

                normalized_part = _anthropic_part_to_assistant_content(part)
                if normalized_part is not None:
                    assistant_text.append(normalized_part)

            flush_assistant_content(assistant_text)

    body: dict[str, Any] = {
        "model": model,
        "stream": bool(request.get("stream", True)),
        "store": False,
        "instructions": _extract_anthropic_system_text(system) or "You are a helpful assistant.",
        "input": input_items,
        "include": ["reasoning.encrypted_content"],
    }

    tools = request.get("tools")
    if isinstance(tools, list) and tools:
        body["tools"] = _convert_anthropic_tools(tools)
        body["tool_choice"] = _convert_anthropic_tool_choice(request.get("tool_choice"))
        body["parallel_tool_calls"] = False

    thinking = _convert_anthropic_thinking(request.get("thinking"))
    if thinking:
        body["reasoning"] = thinking

    return body


def _convert_anthropic_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        result.append(
            {
                "type": "function",
                "name": tool.get("name", ""),
                "description": tool.get("description", ""),
                "parameters": tool.get("input_schema", {}),
                "strict": _normalize_tool_strict(tool.get("strict")),
            }
        )
    return result


def _convert_anthropic_tool_choice(tool_choice: Any) -> Any:
    if not isinstance(tool_choice, dict):
        return "auto"

    choice_type = tool_choice.get("type")
    if choice_type == "tool":
        return {"type": "function", "name": tool_choice.get("name", "")}
    if choice_type == "any":
        return "required"
    if choice_type == "none":
        return "none"
    return "auto"


def _convert_anthropic_thinking(thinking: Any) -> dict[str, str] | None:
    if not thinking:
        return None

    if isinstance(thinking, dict):
        thinking_type = thinking.get("type")
        if thinking_type == "adaptive":
            return {"effort": "high"}
        if thinking_type == "enabled":
            budget = thinking.get("budget_tokens")
            if not isinstance(budget, int):
                budget = thinking.get("budgetTokens")
            if isinstance(budget, int):
                if budget >= 16000:
                    return {"effort": "high"}
                if budget <= 2048:
                    return {"effort": "low"}
            return {"effort": "medium"}
        if thinking_type == "disabled":
            return None

    return {"effort": "medium"}


def _convert_response_format(response_format: Any) -> dict[str, Any] | None:
    """Translate a Chat Completions ``response_format`` into a Responses ``text.format``.

    Upstream rejects the raw ``response_format`` field but accepts the equivalent
    ``text.format`` block, so we flatten the nested Chat Completions shape into it.
    Returns None for the default ``{"type": "text"}`` or anything unrecognized.
    """
    if not isinstance(response_format, dict):
        return None

    format_type = response_format.get("type")
    if format_type == "json_object":
        return {"type": "json_object"}
    if format_type == "json_schema":
        schema = response_format.get("json_schema")
        if not isinstance(schema, dict):
            return None
        result: dict[str, Any] = {"type": "json_schema", "name": schema.get("name", "response")}
        if "schema" in schema:
            result["schema"] = schema["schema"]
        if "strict" in schema:
            result["strict"] = schema["strict"]
        description = schema.get("description")
        if description:
            result["description"] = description
        return result

    return None


def _convert_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert Chat Completions tools to Responses API format."""
    result = []
    for tool in tools:
        if tool.get("type") == "function":
            fn = tool.get("function", {})
            result.append(
                {
                    "type": "function",
                    "name": fn.get("name", ""),
                    "description": fn.get("description", ""),
                    "parameters": fn.get("parameters", {}),
                    "strict": fn.get("strict", False),
                }
            )
    return result
