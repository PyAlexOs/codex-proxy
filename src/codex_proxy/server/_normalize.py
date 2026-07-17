"""Normalize OpenAI-style /responses payloads for the ChatGPT Codex upstream."""

import logging
from typing import Any, Final

log = logging.getLogger(__name__)

_UNSUPPORTED_RESPONSES_PARAMS: Final = {
    "temperature",
    "top_p",
    "frequency_penalty",
    "presence_penalty",
    "max_tokens",
    "max_completion_tokens",
    "max_output_tokens",
    "stop",
    "response_format",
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
    "prompt_cache_retention",
    "safety_identifier",
}


def _normalize_tool_strict(value: Any) -> bool:
    """Normalize tool strictness to a boolean value."""
    return value if isinstance(value, bool) else False


def _normalize_input_content(content: Any) -> Any:
    """Normalize message content parts for ChatGPT codex upstream."""
    if isinstance(content, str):
        return [{"type": "input_text", "text": content}]
    if not isinstance(content, list):
        return content

    normalized: list[Any] = []
    for part in content:
        if not isinstance(part, dict):
            normalized.append(part)
            continue

        if part.get("type") == "text":
            normalized.append({"type": "input_text", "text": part.get("text", "")})
            continue

        if part.get("type") == "image_url":
            image_url = part.get("image_url")
            if isinstance(image_url, dict):
                url = image_url.get("url", "")
                detail = image_url.get("detail")
            else:
                url = image_url or ""
                detail = None

            input_image = {"type": "input_image", "image_url": url}
            if detail:
                input_image["detail"] = detail
            normalized.append(input_image)
            continue

        normalized.append(part)
    return normalized


def _normalize_responses_input(input_value: Any) -> Any:
    """Normalize /responses input items from OpenAI-style payloads."""
    if isinstance(input_value, str):
        return [
            {
                "role": "user",
                "content": [{"type": "input_text", "text": input_value}],
            }
        ]
    if not isinstance(input_value, list):
        return input_value

    normalized: list[Any] = []
    converted = 0
    for item in input_value:
        if not isinstance(item, dict):
            normalized.append(item)
            continue

        if item.get("type") == "message":
            converted += 1
            new_item = dict(item)
            new_item.pop("type", None)
            if "content" in new_item:
                new_item["content"] = _normalize_input_content(new_item["content"])
            normalized.append(new_item)
            continue

        new_item = dict(item)
        if "content" in new_item:
            new_item["content"] = _normalize_input_content(new_item["content"])
        normalized.append(new_item)

    if converted:
        log.info("Normalized %d OpenAI-style input message items on /responses", converted)
    return normalized


def _normalize_responses_tools(tools: Any) -> Any:
    """Accept both Chat Completions and Responses tools schema on /responses."""
    if not isinstance(tools, list):
        return tools

    converted_count = 0
    normalized_tools: list[Any] = []
    for tool in tools:
        if not isinstance(tool, dict):
            normalized_tools.append(tool)
            continue

        fn = tool.get("function")
        if tool.get("type") == "function" and isinstance(fn, dict):
            normalized_tools.append(
                {
                    "type": "function",
                    "name": fn.get("name", ""),
                    "description": fn.get("description", ""),
                    "parameters": fn.get("parameters", {}),
                    "strict": _normalize_tool_strict(fn.get("strict")),
                }
            )
            converted_count += 1
            continue

        if tool.get("type") == "function":
            direct = dict(tool)
            direct["strict"] = _normalize_tool_strict(direct.get("strict"))
            normalized_tools.append(direct)
            continue

        normalized_tools.append(tool)

    if converted_count:
        log.info("Normalized %d chat-style tools on /responses", converted_count)
    return normalized_tools


def _normalize_responses_tool_choice(tool_choice: Any) -> Any:
    """Normalize chat.completions-style tool_choice for /responses."""
    if not isinstance(tool_choice, dict):
        return tool_choice

    fn = tool_choice.get("function")
    if tool_choice.get("type") == "function" and isinstance(fn, dict):
        return {
            "type": "function",
            "name": fn.get("name", ""),
        }

    return tool_choice


def _normalize_responses_body(raw_body: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Normalize OpenAI-style /responses request for ChatGPT codex upstream."""
    body = dict(raw_body)
    client_stream = bool(body.get("stream"))

    dropped = _UNSUPPORTED_RESPONSES_PARAMS & body.keys()
    for key in dropped:
        body.pop(key, None)
    if dropped:
        log.warning("Dropping unsupported /responses parameters: %s", ", ".join(sorted(dropped)))

    # ChatGPT Codex responses endpoint requires instructions.
    # Add a sensible default for OpenAI-compatible clients that omit it.
    if not body.get("instructions"):
        body["instructions"] = "You are a helpful assistant."

    if body.get("store") is not False:
        body["store"] = False

    # OpenAI Responses API allows input as a plain string.
    # Normalize to ChatGPT Codex format that expects a list of input items.
    if "input" in body:
        body["input"] = _normalize_responses_input(body.get("input"))

    if "tools" in body:
        body["tools"] = _normalize_responses_tools(body.get("tools"))
    if "tool_choice" in body:
        body["tool_choice"] = _normalize_responses_tool_choice(body.get("tool_choice"))
    if body.get("tools") and "parallel_tool_calls" not in body:
        # LiteLLM <=1.81.x responses streaming chunks use a fixed tool index (0),
        # which can merge multiple calls in downstream aggregators.
        # Default to sequential tool calls unless the client explicitly opts in.
        body["parallel_tool_calls"] = False

    # ChatGPT Codex responses endpoint currently enforces stream=true.
    # For client stream=false, we aggregate upstream SSE into a final JSON response.
    body["stream"] = True
    return body, client_stream
