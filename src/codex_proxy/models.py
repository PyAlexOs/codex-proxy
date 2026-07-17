"""Parse the live Codex models payload into OpenAI-style model entries."""

from typing import Any


def parse_models_payload(payload: Any) -> list[dict[str, Any]] | None:
    """Map a `{"models": [{"slug": ...}]}` payload to OpenAI `/v1/models` entries.

    Returns None when the payload is malformed or advertises no models, so callers
    can fall back to the static model list.
    """
    if not isinstance(payload, dict):
        return None
    models = payload.get("models")
    if not isinstance(models, list):
        return None

    entries: list[dict[str, Any]] = []
    for model in models:
        if not isinstance(model, dict):
            continue
        slug = model.get("slug")
        if isinstance(slug, str) and slug:
            entries.append({"id": slug, "object": "model", "owned_by": "openai"})

    return entries or None
