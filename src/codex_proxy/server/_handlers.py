"""HTTP request handlers for the OpenAI- and Anthropic-compatible endpoints."""

import json
import logging
from typing import Any, Final

from aiohttp import web

from codex_proxy._cache import AsyncTTLCache
from codex_proxy.auth import ensure_credentials
from codex_proxy.config import (
    CODEX_MODELS,
    CODEX_MODELS_CLIENT_VERSION,
    MODELS_ENDPOINT,
    RESPONSES_ENDPOINT,
)
from codex_proxy.models import parse_models_payload
from codex_proxy.server._constants import (
    _ERROR_DETAIL_LIMIT,
    _ERROR_TEXT_LOG_LIMIT,
    _EVENT_DATA_LOG_LIMIT,
    _MAX_UPSTREAM_ATTEMPTS,
    _REQUEST_BODY_LOG_LIMIT,
    _SSE_DATA_LOG_LIMIT,
    _UPSTREAM_TIMEOUT_SECONDS,
)
from codex_proxy.server._errors import (
    _build_anthropic_error_payload,
    _build_error_payload,
    _write_chat_stream_error,
    _write_responses_stream_error,
)
from codex_proxy.server._normalize import _normalize_responses_body
from codex_proxy.server._streaming import (
    _aggregate_nonstream_chat_completion,
    _ensure_stream_prepared,
    _make_stream_response,
    _parse_sse_data_line,
)
from codex_proxy.server._tokens import _estimate_anthropic_input_tokens
from codex_proxy.server._upstream import (
    _build_upstream_headers,
    _is_retriable_upstream_event,
    _read_upstream_text,
    _should_retry_upstream_error,
)
from codex_proxy.translator import (
    AnthropicStreamTranslator,
    ResponseStreamTranslator,
    anthropic_messages_to_responses,
    chat_to_responses,
)

log = logging.getLogger(__name__)


async def handle_health(request: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})


# Live model list is fetched from the codex backend and cached: 6h on success
# (models change rarely), 5min on failure (recover soon without spamming upstream).
_MODELS_CACHE_TTL_SECONDS: Final = 6 * 60 * 60
_MODELS_ERROR_TTL_SECONDS: Final = 5 * 60
_models_cache: Final[AsyncTTLCache[list[dict[str, Any]]]] = AsyncTTLCache(
    ttl=_MODELS_CACHE_TTL_SECONDS,
    error_ttl=_MODELS_ERROR_TTL_SECONDS,
    fallback=CODEX_MODELS,
)


async def handle_models(request: web.Request) -> web.Response:
    data = await _get_models(request)
    return web.json_response({"object": "list", "data": data})


async def _get_models(request: web.Request) -> list[dict[str, Any]]:
    """Return the cached model list, refreshing from upstream when it has expired."""
    return await _models_cache.get(lambda: _fetch_live_models(request))


async def _fetch_live_models(request: web.Request) -> list[dict[str, Any]] | None:
    """Fetch the live codex model list; return None to fall back to the static list."""
    try:
        credentials = await ensure_credentials()
    except RuntimeError:
        return None

    try:
        session = request.app["upstream_session"]
        headers = _build_upstream_headers(credentials, accept="application/json")
        url = f"{MODELS_ENDPOINT}?client_version={CODEX_MODELS_CLIENT_VERSION}"
        upstream = await session.get(url, headers=headers, timeout=_UPSTREAM_TIMEOUT_SECONDS)
        if upstream.status_code != 200:
            return None
        return parse_models_payload(upstream.json())
    except Exception:
        log.warning("Live models fetch failed; using static list", exc_info=True)
        return None


async def handle_chat_completions(request: web.Request) -> web.StreamResponse | web.Response:
    """Main proxy endpoint: translate and forward to ChatGPT backend."""
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "Invalid JSON"}, status=400)

    try:
        credentials = await ensure_credentials()
    except RuntimeError as e:
        return web.json_response({"error": str(e)}, status=401)

    client_stream = bool(body.get("stream"))
    model = body.get("model", "gpt-5.1")
    responses_body = chat_to_responses(body)

    headers = _build_upstream_headers(credentials, accept="text/event-stream")

    translator = ResponseStreamTranslator(model)
    response = _make_stream_response() if client_stream else None

    tools_count = len(responses_body.get("tools", []))
    log.info(
        "Upstream request: model=%s, tools=%d, tool_choice=%s, input_items=%d",
        responses_body.get("model"),
        tools_count,
        responses_body.get("tool_choice", "N/A"),
        len(responses_body.get("input", [])),
    )
    log.debug("Upstream request body: %s", json.dumps(responses_body)[:_REQUEST_BODY_LOG_LIMIT])

    session = request.app["upstream_session"]
    for attempt in range(1, _MAX_UPSTREAM_ATTEMPTS + 1):
        sent_to_client = bool(response is not None and response.prepared)
        try:
            upstream = await session.post(
                RESPONSES_ENDPOINT,
                json=responses_body,
                headers=headers,
                stream=True,
                timeout=_UPSTREAM_TIMEOUT_SECONDS,
            )

            if upstream.status_code != 200:
                error_text = await _read_upstream_text(upstream)
                log.error(
                    "Upstream error %d: %s",
                    upstream.status_code,
                    error_text[:_ERROR_TEXT_LOG_LIMIT],
                )
                return web.json_response(
                    _build_error_payload(
                        f"ChatGPT API error: {upstream.status_code}",
                        "upstream_error",
                        error_text[:_ERROR_DETAIL_LIMIT],
                    ),
                    status=upstream.status_code,
                )

            if client_stream and response is not None:
                retry_stream = False
                async for line_bytes in upstream.aiter_lines():
                    line = line_bytes.decode() if isinstance(line_bytes, bytes) else line_bytes
                    line = line.strip()
                    if not line or not line.startswith("data: "):
                        continue

                    data_str = line[6:]
                    if data_str == "[DONE]":
                        await _ensure_stream_prepared(response, request)
                        await response.write(b"data: [DONE]\n\n")
                        return response

                    try:
                        event_data = json.loads(data_str)
                    except json.JSONDecodeError:
                        log.warning("Unparseable SSE data: %s", data_str[:_SSE_DATA_LOG_LIMIT])
                        continue

                    event_type = event_data.get("type", "")
                    if event_type in {"error", "response.failed"}:
                        retriable_event = (
                            not sent_to_client
                            and attempt < _MAX_UPSTREAM_ATTEMPTS
                            and _is_retriable_upstream_event(event_type, event_data)
                        )
                        log_method = log.warning if retriable_event else log.error
                        log_method(
                            "Upstream streaming event %s: %s",
                            event_type,
                            json.dumps(event_data)[:_EVENT_DATA_LOG_LIMIT],
                        )
                        if retriable_event:
                            retry_stream = True
                            break

                    sse_lines = translator.translate_event(event_type, event_data)
                    for sse_line in sse_lines:
                        await _ensure_stream_prepared(response, request)
                        await response.write(sse_line.encode())
                        sent_to_client = True
                        if _parse_sse_data_line(sse_line) == "[DONE]":
                            return response

                if retry_stream:
                    log.warning(
                        "Retrying upstream chat completion after transient stream event (%d/%d)",
                        attempt,
                        _MAX_UPSTREAM_ATTEMPTS,
                    )
                    continue

                await _ensure_stream_prepared(response, request)
                await response.write(b"data: [DONE]\n\n")
                return response

            translated_chunks: list[dict[str, Any]] = []
            retry_nonstream = False
            async for line_bytes in upstream.aiter_lines():
                line = line_bytes.decode() if isinstance(line_bytes, bytes) else line_bytes
                line = line.strip()
                if not line or not line.startswith("data: "):
                    continue

                data_str = line[6:]
                if data_str == "[DONE]":
                    break

                try:
                    event_data = json.loads(data_str)
                except json.JSONDecodeError:
                    log.warning("Unparseable upstream SSE data: %s", data_str[:_SSE_DATA_LOG_LIMIT])
                    continue

                event_type = event_data.get("type", "")
                if event_type in {"error", "response.failed"}:
                    retriable_event = (
                        not translated_chunks
                        and attempt < _MAX_UPSTREAM_ATTEMPTS
                        and _is_retriable_upstream_event(event_type, event_data)
                    )
                    log_method = log.warning if retriable_event else log.error
                    log_method(
                        "Upstream non-stream event %s: %s",
                        event_type,
                        json.dumps(event_data)[:_EVENT_DATA_LOG_LIMIT],
                    )
                    if retriable_event:
                        retry_nonstream = True
                        break

                sse_lines = translator.translate_event(event_type, event_data)
                for sse_line in sse_lines:
                    translated_payload = _parse_sse_data_line(sse_line)
                    if translated_payload is None:
                        continue
                    if translated_payload == "[DONE]":
                        break

                    try:
                        translated_chunk = json.loads(translated_payload)
                    except json.JSONDecodeError:
                        continue

                    if not isinstance(translated_chunk, dict):
                        continue
                    if "error" in translated_chunk:
                        return web.json_response({"error": translated_chunk["error"]}, status=502)
                    translated_chunks.append(translated_chunk)

            if retry_nonstream:
                log.warning(
                    "Retrying upstream non-stream chat completion after transient stream event (%d/%d)",
                    attempt,
                    _MAX_UPSTREAM_ATTEMPTS,
                )
                continue

            completion = _aggregate_nonstream_chat_completion(translated_chunks)
            if completion is not None:
                return web.json_response(completion)

            return web.json_response(
                _build_error_payload("Missing translated completion data", "upstream_error"),
                status=502,
            )

        except Exception as e:
            if _should_retry_upstream_error(e, attempt, sent_to_client):
                log.warning(
                    "Retrying upstream chat completion after transient error (%d/%d): %s",
                    attempt,
                    _MAX_UPSTREAM_ATTEMPTS,
                    e,
                )
                continue

            log.error("Connection error: %s", e)
            if client_stream and response is not None and response.prepared:
                return await _write_chat_stream_error(
                    request,
                    response,
                    str(e),
                    "connection_error",
                )
            return web.json_response(
                _build_error_payload(str(e), "connection_error"),
                status=502,
            )

    return web.json_response(
        _build_error_payload("Failed to connect to upstream", "connection_error"),
        status=502,
    )


async def handle_messages(request: web.Request) -> web.StreamResponse | web.Response:
    """Expose an Anthropic-compatible /v1/messages endpoint for Claude Code."""
    try:
        raw_body = await request.json()
    except json.JSONDecodeError:
        return web.json_response(
            _build_anthropic_error_payload("Invalid JSON", "invalid_request_error"),
            status=400,
        )

    client_stream = bool(raw_body.get("stream", False))
    body = anthropic_messages_to_responses(raw_body)
    body["stream"] = True
    response_model = (
        raw_body.get("model") if isinstance(raw_body.get("model"), str) else body["model"]
    )

    try:
        credentials = await ensure_credentials()
    except RuntimeError as e:
        return web.json_response(
            _build_anthropic_error_payload(str(e), "authentication_error"),
            status=401,
        )

    headers = _build_upstream_headers(credentials, accept="text/event-stream")

    session = request.app["upstream_session"]
    response = _make_stream_response() if client_stream else None
    for attempt in range(1, _MAX_UPSTREAM_ATTEMPTS + 1):
        sent_to_client = bool(response is not None and response.prepared)
        translator = AnthropicStreamTranslator(response_model)
        try:
            upstream = await session.post(
                RESPONSES_ENDPOINT,
                json=body,
                headers=headers,
                stream=True,
                timeout=_UPSTREAM_TIMEOUT_SECONDS,
            )

            if upstream.status_code != 200:
                error_text = await _read_upstream_text(upstream)
                log.error(
                    "Upstream /messages error %d: %s",
                    upstream.status_code,
                    error_text[:_ERROR_TEXT_LOG_LIMIT],
                )
                return web.json_response(
                    _build_anthropic_error_payload(
                        error_text[:_ERROR_TEXT_LOG_LIMIT], "upstream_error"
                    ),
                    status=upstream.status_code,
                )

            retry_stream = False
            async for line_bytes in upstream.aiter_lines():
                line = line_bytes.decode() if isinstance(line_bytes, bytes) else line_bytes
                line = line.strip()
                if not line or not line.startswith("data: "):
                    continue

                data_str = line[6:]
                if data_str == "[DONE]":
                    break

                try:
                    event_data = json.loads(data_str)
                except json.JSONDecodeError:
                    log.warning(
                        "Unparseable upstream SSE data on /messages: %s",
                        data_str[:_SSE_DATA_LOG_LIMIT],
                    )
                    continue

                event_type = event_data.get("type", "")
                if event_type in {"error", "response.failed"}:
                    retriable_event = (
                        not sent_to_client
                        and attempt < _MAX_UPSTREAM_ATTEMPTS
                        and _is_retriable_upstream_event(event_type, event_data)
                    )
                    log_method = log.warning if retriable_event else log.error
                    log_method(
                        "Upstream Anthropic event %s: %s",
                        event_type,
                        json.dumps(event_data)[:_EVENT_DATA_LOG_LIMIT],
                    )
                    if retriable_event:
                        retry_stream = True
                        break
                    if client_stream and response is not None:
                        for sse_line in translator.translate_event(event_type, event_data):
                            await _ensure_stream_prepared(response, request)
                            await response.write(sse_line.encode())
                        return response
                    return web.json_response(
                        {"type": "error", "error": event_data.get("error", event_data)}, status=502
                    )

                sse_lines = translator.translate_event(event_type, event_data)
                if client_stream and response is not None:
                    for sse_line in sse_lines:
                        await _ensure_stream_prepared(response, request)
                        await response.write(sse_line.encode())
                        sent_to_client = True

            if retry_stream:
                log.warning(
                    "Retrying upstream /messages request after transient stream event (%d/%d)",
                    attempt,
                    _MAX_UPSTREAM_ATTEMPTS,
                )
                continue

            if client_stream and response is not None:
                await _ensure_stream_prepared(response, request)
                return response

            if translator.closed:
                return web.json_response(translator.build_response())

            return web.json_response(
                _build_anthropic_error_payload(
                    "Missing response.completed event", "upstream_error"
                ),
                status=502,
            )

        except Exception as e:
            if _should_retry_upstream_error(e, attempt, sent_to_client):
                log.warning(
                    "Retrying upstream /messages request after transient error (%d/%d): %s",
                    attempt,
                    _MAX_UPSTREAM_ATTEMPTS,
                    e,
                )
                continue

            log.error("Connection error on /messages: %s", e)
            if client_stream and response is not None and response.prepared:
                error_payload = {
                    "type": "error",
                    "error": {"type": "connection_error", "message": str(e)},
                }
                await response.write(
                    f"event: error\ndata: {json.dumps(error_payload, ensure_ascii=False)}\n\n".encode()
                )
                return response
            return web.json_response(
                _build_anthropic_error_payload(str(e), "connection_error"),
                status=502,
            )

    return web.json_response(
        _build_anthropic_error_payload("Failed to connect to upstream", "connection_error"),
        status=502,
    )


async def handle_count_tokens(request: web.Request) -> web.Response:
    """Expose Anthropic-compatible input token estimation."""
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "Invalid JSON"}, status=400)
    return web.json_response(_estimate_anthropic_input_tokens(body), status=200)


async def handle_responses(request: web.Request) -> web.StreamResponse | web.Response:
    """Forward OpenAI Responses API requests directly to ChatGPT backend."""
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "Invalid JSON"}, status=400)
    body, client_stream = _normalize_responses_body(body)

    try:
        credentials = await ensure_credentials()
    except RuntimeError as e:
        return web.json_response({"error": str(e)}, status=401)

    headers = _build_upstream_headers(
        credentials,
        accept="text/event-stream",
    )

    log.info(
        "Upstream /responses request: model=%s, stream=%s, input_items=%d",
        body.get("model"),
        client_stream,
        len(body.get("input", [])) if isinstance(body.get("input"), list) else 0,
    )
    log.debug("Upstream /responses request body: %s", json.dumps(body)[:_REQUEST_BODY_LOG_LIMIT])

    session = request.app["upstream_session"]
    response = _make_stream_response() if client_stream else None
    for attempt in range(1, _MAX_UPSTREAM_ATTEMPTS + 1):
        sent_to_client = bool(response is not None and response.prepared)
        try:
            upstream = await session.post(
                RESPONSES_ENDPOINT,
                json=body,
                headers=headers,
                stream=True,
                timeout=_UPSTREAM_TIMEOUT_SECONDS,
            )

            if upstream.status_code != 200:
                error_text = await _read_upstream_text(upstream)
                log.error(
                    "Upstream /responses error %d: %s",
                    upstream.status_code,
                    error_text[:_ERROR_TEXT_LOG_LIMIT],
                )
                try:
                    return web.json_response(json.loads(error_text), status=upstream.status_code)
                except json.JSONDecodeError:
                    return web.Response(text=error_text, status=upstream.status_code)

            if client_stream and response is not None:
                async for chunk in upstream.aiter_content():
                    await _ensure_stream_prepared(response, request)
                    await response.write(chunk if isinstance(chunk, bytes) else chunk.encode())
                    sent_to_client = True
                await _ensure_stream_prepared(response, request)
                return response

            completed_response: dict[str, Any] | None = None
            async for line_bytes in upstream.aiter_lines():
                line = line_bytes.decode() if isinstance(line_bytes, bytes) else line_bytes
                line = line.strip()
                if not line or not line.startswith("data: "):
                    continue

                data_str = line[6:]
                if data_str == "[DONE]":
                    break

                try:
                    event_data = json.loads(data_str)
                except json.JSONDecodeError:
                    continue

                event_type = event_data.get("type", "")
                if event_type == "response.completed":
                    response_obj = event_data.get("response")
                    if isinstance(response_obj, dict):
                        completed_response = response_obj
                elif event_type in {"error", "response.failed"}:
                    return web.json_response(event_data, status=502)

            if completed_response is not None:
                return web.json_response(completed_response, status=200)

            return web.json_response(
                _build_error_payload("Missing response.completed event", "upstream_error"),
                status=502,
            )

        except Exception as e:
            if _should_retry_upstream_error(e, attempt, sent_to_client):
                log.warning(
                    "Retrying upstream /responses request after transient error (%d/%d): %s",
                    attempt,
                    _MAX_UPSTREAM_ATTEMPTS,
                    e,
                )
                continue

            log.error("Connection error on /responses: %s", e)
            if client_stream and response is not None and response.prepared:
                return await _write_responses_stream_error(
                    request,
                    response,
                    str(e),
                    "connection_error",
                )
            return web.json_response(
                _build_error_payload(str(e), "connection_error"),
                status=502,
            )

    return web.json_response(
        _build_error_payload("Failed to connect to upstream", "connection_error"),
        status=502,
    )
