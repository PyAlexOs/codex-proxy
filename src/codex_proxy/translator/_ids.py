"""Identifier normalization and length caps for Responses/Anthropic id formats."""

import uuid
from typing import Final

# Length caps for generated identifiers (Responses / Anthropic id formats).
_TOOL_CALL_ID_MAX_LENGTH: Final = 64
_TOOL_USE_ID_SUFFIX_LENGTH: Final = 40
_TOOL_USE_ID_HEX_LENGTH: Final = 12
_CHAT_COMPLETION_ID_HEX_LENGTH: Final = 12
_MESSAGE_ID_HEX_LENGTH: Final = 24


def _normalize_tool_call_id(call_id: str) -> str:
    """Ensure tool call ID starts with 'fc_' and is <= _TOOL_CALL_ID_MAX_LENGTH chars."""
    if not call_id.startswith("fc_"):
        call_id = f"fc_{call_id}"
    return call_id[:_TOOL_CALL_ID_MAX_LENGTH]


def _tool_call_id_to_anthropic(call_id: str) -> str:
    """Convert an upstream function call ID into an Anthropic-style tool_use ID."""
    normalized = _normalize_tool_call_id(call_id)
    suffix = normalized[3:] if normalized.startswith("fc_") else normalized
    suffix = suffix.replace("-", "").replace("_", "")
    return (
        f"toolu_{suffix[:_TOOL_USE_ID_SUFFIX_LENGTH] or uuid.uuid4().hex[:_TOOL_USE_ID_HEX_LENGTH]}"
    )
