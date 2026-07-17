"""Rough Anthropic input-token estimation for /v1/messages/count_tokens."""

import json
from typing import Any


def _estimate_anthropic_input_tokens(payload: dict[str, Any]) -> dict[str, int]:
    """Estimate Anthropic input tokens with a rough chars/4 heuristic."""
    total_chars = 0

    system = payload.get("system")
    if isinstance(system, str):
        total_chars += len(system)
    elif isinstance(system, list):
        for block in system:
            if isinstance(block, dict) and block.get("type") == "text":
                total_chars += len(block.get("text", ""))

    messages = payload.get("messages", [])
    if isinstance(messages, list):
        for message in messages:
            if not isinstance(message, dict):
                continue
            content = message.get("content")
            if isinstance(content, str):
                total_chars += len(content)
                continue
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text":
                    total_chars += len(block.get("text", ""))
                elif block.get("type") == "tool_result":
                    tool_content = block.get("content", "")
                    if isinstance(tool_content, str):
                        total_chars += len(tool_content)
                    else:
                        total_chars += len(json.dumps(tool_content, ensure_ascii=False))

    return {"input_tokens": max(1, total_chars // 4)}
