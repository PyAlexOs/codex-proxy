"""Content-part extraction and conversion shared by the request converters."""

import json
from typing import Any


def _extract_text(content: Any) -> str:
    """Extract plain text from content (string or content parts array)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if not isinstance(part, dict):
                continue
            if part.get("type") in {"text", "output_text"}:
                parts.append(part.get("text", ""))
        return "\n".join(parts)
    return str(content) if content else ""


def _to_input_content(content: Any) -> list[dict[str, Any]]:
    """Convert message content to Responses API input content format."""
    if isinstance(content, str):
        return [{"type": "input_text", "text": content}]
    if isinstance(content, list):
        result = []
        for part in content:
            if isinstance(part, dict):
                if part.get("type") in {"text", "output_text"}:
                    result.append({"type": "input_text", "text": part.get("text", "")})
                elif part.get("type") == "image_url":
                    image_url = part.get("image_url")
                    if isinstance(image_url, dict):
                        url = image_url.get("url", "")
                        detail = image_url.get("detail")
                    else:
                        url = image_url or ""
                        detail = None

                    input_image: dict[str, Any] = {"type": "input_image", "image_url": url}
                    if detail:
                        input_image["detail"] = detail
                    result.append(input_image)
                elif part.get("type") == "image":
                    anthropic_image = _anthropic_image_to_input_image(part)
                    if anthropic_image is not None:
                        result.append(anthropic_image)
        return result
    return [{"type": "input_text", "text": str(content)}]


def _as_content_blocks(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, list):
        return [part for part in content if isinstance(part, dict)]
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return []


def _extract_anthropic_system_text(system: Any) -> str:
    if isinstance(system, str):
        return system
    if isinstance(system, list):
        parts: list[str] = []
        for block in system:
            if isinstance(block, dict) and block.get("type") == "text":
                text = block.get("text", "")
                if text:
                    parts.append(text)
        return "\n\n".join(parts)
    return ""


def _anthropic_part_to_input_content(part: dict[str, Any]) -> dict[str, Any] | None:
    part_type = part.get("type")
    if part_type == "text":
        return {"type": "input_text", "text": part.get("text", "")}
    if part_type == "image":
        return _anthropic_image_to_input_image(part)
    return None


def _anthropic_part_to_assistant_content(part: dict[str, Any]) -> dict[str, Any] | None:
    if part.get("type") == "text":
        return {"type": "output_text", "text": part.get("text", "")}
    return None


def _anthropic_image_to_input_image(part: dict[str, Any]) -> dict[str, Any] | None:
    source = part.get("source")
    if not isinstance(source, dict):
        return None

    if source.get("type") == "base64":
        media_type = source.get("media_type", "image/png")
        data = source.get("data", "")
        return {
            "type": "input_image",
            "image_url": f"data:{media_type};base64,{data}",
        }

    if source.get("type") == "url":
        url = source.get("url", "")
        if isinstance(url, str) and url:
            return {"type": "input_image", "image_url": url}

    return None


def _extract_tool_result_output(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return json.dumps(content, ensure_ascii=False) if content is not None else ""
