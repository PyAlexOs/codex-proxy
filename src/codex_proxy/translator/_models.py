"""Model-name aliasing and tool-strictness normalization."""

from typing import Any

_CLAUDE_MODEL_ALIASES = {
    "claude-opus": "gpt-5.4",
    "claude-sonnet": "gpt-5.3-codex",
    "claude-haiku": "gpt-5.4-mini",
}


def _normalize_model_name(model: Any, default: str) -> str:
    if not isinstance(model, str) or not model:
        return default
    if "/" in model:
        model = model.split("/", 1)[1]
    lowered = model.lower()
    for prefix, target in _CLAUDE_MODEL_ALIASES.items():
        if lowered.startswith(prefix):
            return target
    return model


def _normalize_tool_strict(value: Any) -> bool:
    return value if isinstance(value, bool) else False
