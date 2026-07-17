"""Upstream request helpers: auth headers, retry predicates, body reading."""

import json
from typing import Any

from curl_cffi.requests.exceptions import RequestException

from codex_proxy.auth import extract_account_id
from codex_proxy.server._constants import (
    _MAX_UPSTREAM_ATTEMPTS,
    _RETRIABLE_UPSTREAM_ERROR_CODES,
    _RETRIABLE_UPSTREAM_EVENT_MARKERS,
)


def _build_upstream_headers(credentials: dict[str, Any], accept: str) -> dict[str, str]:
    """Build auth headers for ChatGPT backend requests."""
    access_token = credentials["access_token"]
    account_id = credentials.get("account_id") or extract_account_id(access_token)
    return {
        "Authorization": f"Bearer {access_token}",
        "chatgpt-account-id": account_id,
        "OpenAI-Beta": "responses=experimental",
        "Content-Type": "application/json",
        "Accept": accept,
    }


def _is_retriable_upstream_error(exc: Exception) -> bool:
    """Return whether an upstream curl/network error is worth one reconnect attempt."""
    code = getattr(exc, "code", None)
    if isinstance(exc, RequestException) and code in _RETRIABLE_UPSTREAM_ERROR_CODES:
        return True

    lowered = str(exc).lower()
    return "connection reset by peer" in lowered or "recv failure" in lowered


def _should_retry_upstream_error(exc: Exception, attempt: int, sent_to_client: bool) -> bool:
    """Retry only before any downstream bytes are sent."""
    return (
        not sent_to_client
        and attempt < _MAX_UPSTREAM_ATTEMPTS
        and _is_retriable_upstream_error(exc)
    )


def _is_retriable_upstream_event(event_type: str, event_data: dict[str, Any]) -> bool:
    """Return whether an upstream SSE error event looks transient."""
    if event_type not in {"error", "response.failed"}:
        return False

    lowered = json.dumps(event_data, ensure_ascii=False).lower()
    return any(marker in lowered for marker in _RETRIABLE_UPSTREAM_EVENT_MARKERS)


async def _read_upstream_text(upstream: Any) -> str:
    """Read full upstream response body as text."""
    try:
        chunks = []
        async for chunk in upstream.aiter_content():
            chunks.append(chunk.decode(errors="replace") if isinstance(chunk, bytes) else chunk)
        return "".join(chunks)
    except Exception:
        text = getattr(upstream, "text", "")
        if isinstance(text, bytes):
            return text.decode(errors="replace")
        return str(text)
