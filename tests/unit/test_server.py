"""Tests for server routing and /responses normalization."""

import pytest

from codex_proxy.server import (
    _aggregate_nonstream_chat_completion,
    _estimate_anthropic_input_tokens,
    _normalize_responses_body,
    _parse_sse_data_line,
    create_app,
    handle_chat_completions,
    handle_count_tokens,
    handle_messages,
    handle_responses,
)


def _post_paths() -> set[str]:
    app = create_app()
    paths: set[str] = set()
    for route in app.router.routes():
        if route.method != "POST":
            continue
        path = route.resource.get_info().get("path")
        if path:
            paths.add(path)
    return paths


def test_post_routes_include_chat_completions_and_responses() -> None:
    paths = _post_paths()
    assert "/v1/chat/completions" in paths
    assert "/chat/completions" in paths
    assert "/v1/responses" in paths
    assert "/responses" in paths
    assert "/v1/messages" in paths
    assert "/messages" in paths
    assert "/v1/messages/count_tokens" in paths
    assert "/messages/count_tokens" in paths


def test_normalize_responses_body_drops_unsupported_params_and_sets_defaults() -> None:
    body, client_stream = _normalize_responses_body(
        {
            "model": "gpt-5.3-codex",
            "input": "hi",
            "temperature": 0.2,
            "max_output_tokens": 256,
            "max_completion_tokens": 123,
            "service_tier": "default",
            "prompt_cache_retention": {"type": "ephemeral"},
            "safety_identifier": "factory-cli",
            "stream": False,
        }
    )
    assert client_stream is False
    assert "temperature" not in body
    assert "max_output_tokens" not in body
    assert "max_completion_tokens" not in body
    assert "service_tier" not in body
    assert "prompt_cache_retention" not in body
    assert "safety_identifier" not in body
    assert body["instructions"] == "You are a helpful assistant."
    assert body["store"] is False
    assert body["stream"] is True
    assert body["input"] == [{"role": "user", "content": [{"type": "input_text", "text": "hi"}]}]


def test_normalize_responses_body_keeps_existing_values() -> None:
    body, client_stream = _normalize_responses_body(
        {
            "model": "gpt-5.3-codex",
            "input": [{"role": "user", "content": [{"type": "input_text", "text": "hi"}]}],
            "instructions": "Custom instruction",
            "store": False,
            "stream": True,
        }
    )
    assert client_stream is True
    assert body["instructions"] == "Custom instruction"
    assert body["store"] is False
    assert body["stream"] is True


def test_normalize_responses_body_converts_chat_style_tools_and_tool_choice() -> None:
    body, _ = _normalize_responses_body(
        {
            "model": "gpt-5.3-codex",
            "input": "hi",
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": "search_docs",
                        "description": "Search docs",
                        "parameters": {"type": "object", "properties": {}},
                    },
                }
            ],
            "tool_choice": {
                "type": "function",
                "function": {"name": "search_docs"},
            },
        }
    )

    assert body["tools"] == [
        {
            "type": "function",
            "name": "search_docs",
            "description": "Search docs",
            "parameters": {"type": "object", "properties": {}},
            "strict": False,
        }
    ]
    assert body["tool_choice"] == {"type": "function", "name": "search_docs"}


def test_normalize_responses_body_keeps_responses_style_tools_unchanged() -> None:
    body, _ = _normalize_responses_body(
        {
            "model": "gpt-5.3-codex",
            "input": "hi",
            "tools": [
                {
                    "type": "function",
                    "name": "search_docs",
                    "description": "Search docs",
                    "parameters": {"type": "object"},
                    "strict": True,
                }
            ],
            "tool_choice": {"type": "function", "name": "search_docs"},
        }
    )

    assert body["tools"] == [
        {
            "type": "function",
            "name": "search_docs",
            "description": "Search docs",
            "parameters": {"type": "object"},
            "strict": True,
        }
    ]
    assert body["tool_choice"] == {"type": "function", "name": "search_docs"}


def test_normalize_responses_body_normalizes_litellm_input_and_strict_null() -> None:
    body, _ = _normalize_responses_body(
        {
            "model": "gpt-5.3-codex",
            "input": [
                {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "hi"}],
                },
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "text", "text": "hello"}],
                },
            ],
            "tools": [
                {
                    "type": "function",
                    "name": "search_docs",
                    "description": "Search docs",
                    "parameters": {"type": "object"},
                    "strict": None,
                }
            ],
        }
    )

    assert body["input"] == [
        {
            "role": "user",
            "content": [{"type": "input_text", "text": "hi"}],
        },
        {
            "role": "assistant",
            "content": [{"type": "input_text", "text": "hello"}],
        },
    ]
    assert body["tools"] == [
        {
            "type": "function",
            "name": "search_docs",
            "description": "Search docs",
            "parameters": {"type": "object"},
            "strict": False,
        }
    ]
    assert body["parallel_tool_calls"] is False


def test_normalize_responses_body_converts_openai_image_parts() -> None:
    body, _ = _normalize_responses_body(
        {
            "model": "gpt-5.3-codex",
            "input": [
                {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "describe"},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": "https://example.com/cat.png",
                                "detail": "low",
                            },
                        },
                    ],
                }
            ],
        }
    )

    assert body["input"] == [
        {
            "role": "user",
            "content": [
                {"type": "input_text", "text": "describe"},
                {
                    "type": "input_image",
                    "image_url": "https://example.com/cat.png",
                    "detail": "low",
                },
            ],
        }
    ]


def test_normalize_responses_body_keeps_explicit_parallel_tool_calls() -> None:
    body, _ = _normalize_responses_body(
        {
            "model": "gpt-5.3-codex",
            "input": "hi",
            "tools": [
                {
                    "type": "function",
                    "name": "search_docs",
                    "description": "Search docs",
                    "parameters": {"type": "object"},
                }
            ],
            "parallel_tool_calls": True,
        }
    )

    assert body["parallel_tool_calls"] is True


def test_parse_sse_data_line_extracts_payload() -> None:
    assert _parse_sse_data_line('data: {"ok":true}\n\n') == '{"ok":true}'
    assert _parse_sse_data_line("event: ping") is None


def test_aggregate_nonstream_chat_completion_text() -> None:
    completion = _aggregate_nonstream_chat_completion(
        [
            {
                "id": "chatcmpl-test",
                "object": "chat.completion.chunk",
                "created": 123,
                "model": "gpt-5.3-codex",
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": ""},
                        "finish_reason": None,
                    }
                ],
            },
            {
                "id": "chatcmpl-test",
                "object": "chat.completion.chunk",
                "created": 123,
                "model": "gpt-5.3-codex",
                "choices": [{"index": 0, "delta": {"content": "Hel"}, "finish_reason": None}],
            },
            {
                "id": "chatcmpl-test",
                "object": "chat.completion.chunk",
                "created": 123,
                "model": "gpt-5.3-codex",
                "choices": [{"index": 0, "delta": {"content": "lo"}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 2,
                    "total_tokens": 3,
                    "prompt_tokens_details": {"cached_tokens": 0},
                },
            },
        ]
    )
    assert completion is not None
    assert completion["object"] == "chat.completion"
    assert completion["model"] == "gpt-5.3-codex"
    assert completion["choices"][0]["message"]["role"] == "assistant"
    assert completion["choices"][0]["message"]["content"] == "Hello"
    assert completion["choices"][0]["finish_reason"] == "stop"
    assert completion["usage"]["total_tokens"] == 3


def test_aggregate_nonstream_chat_completion_tool_calls() -> None:
    completion = _aggregate_nonstream_chat_completion(
        [
            {
                "id": "chatcmpl-tool",
                "object": "chat.completion.chunk",
                "created": 456,
                "model": "gpt-5.3-codex",
                "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
            },
            {
                "id": "chatcmpl-tool",
                "object": "chat.completion.chunk",
                "created": 456,
                "model": "gpt-5.3-codex",
                "choices": [
                    {
                        "index": 0,
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "fc_123",
                                    "type": "function",
                                    "function": {"name": "search_docs", "arguments": ""},
                                }
                            ]
                        },
                        "finish_reason": None,
                    }
                ],
            },
            {
                "id": "chatcmpl-tool",
                "object": "chat.completion.chunk",
                "created": 456,
                "model": "gpt-5.3-codex",
                "choices": [
                    {
                        "index": 0,
                        "delta": {
                            "tool_calls": [{"index": 0, "function": {"arguments": '{"q":"hel'}}]
                        },
                        "finish_reason": None,
                    }
                ],
            },
            {
                "id": "chatcmpl-tool",
                "object": "chat.completion.chunk",
                "created": 456,
                "model": "gpt-5.3-codex",
                "choices": [
                    {
                        "index": 0,
                        "delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'lo"}'}}]},
                        "finish_reason": "tool_calls",
                    }
                ],
            },
        ]
    )
    assert completion is not None
    message = completion["choices"][0]["message"]
    assert message["role"] == "assistant"
    assert message["content"] is None
    assert message["tool_calls"][0]["id"] == "fc_123"
    assert message["tool_calls"][0]["function"]["name"] == "search_docs"
    assert message["tool_calls"][0]["function"]["arguments"] == '{"q":"hello"}'
    assert completion["choices"][0]["finish_reason"] == "tool_calls"


def test_estimate_anthropic_input_tokens_counts_system_messages_and_tool_results() -> None:
    payload = {
        "system": [{"type": "text", "text": "Be careful."}],
        "messages": [
            {"role": "user", "content": [{"type": "text", "text": "Hello"}]},
            {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "World"}],
            },
        ],
    }

    result = _estimate_anthropic_input_tokens(payload)

    assert result["input_tokens"] > 0


class _FakeRequest:
    def __init__(self, body, app):
        self._body = body
        self.app = app

    async def json(self):
        return self._body


class _FakeRequestError(Exception):
    def __init__(self, message: str, code: int):
        super().__init__(message)
        self.code = code


class _FakeStreamResponse:
    def __init__(self):
        self.content_type = None
        self.headers = {}
        self.prepared = False
        self.writes: list[bytes] = []

    async def prepare(self, request):
        self.prepared = True
        return self

    async def write(self, data):
        self.writes.append(data if isinstance(data, bytes) else data.encode())


class _FakeUpstreamLines:
    def __init__(self, items, status_code=200):
        self._items = list(items)
        self.status_code = status_code

    async def aiter_lines(self):
        for item in self._items:
            if isinstance(item, Exception):
                raise item
            yield item


class _FakeUpstreamContent:
    def __init__(self, items, status_code=200):
        self._items = list(items)
        self.status_code = status_code

    async def aiter_content(self):
        for item in self._items:
            if isinstance(item, Exception):
                raise item
            yield item


class _FakeSession:
    def __init__(self, upstreams):
        self._upstreams = list(upstreams)
        self.calls = 0

    async def post(self, *args, **kwargs):
        upstream = self._upstreams[self.calls]
        self.calls += 1
        return upstream


class _FakeJsonResponse:
    def __init__(self, data, status=200):
        self.data = data
        self.status = status


async def _fake_credentials():
    return {"access_token": "test-token", "account_id": "acct_test"}


@pytest.mark.asyncio
async def test_handle_chat_completions_retries_before_first_downstream_byte(monkeypatch) -> None:
    first_error = _FakeRequestError(
        "Failed to perform, curl: (35) Recv failure: Connection reset by peer",
        35,
    )
    session = _FakeSession(
        [
            _FakeUpstreamLines([first_error]),
            _FakeUpstreamLines(
                [
                    'data: {"type":"response.output_item.added","item":{"type":"message","role":"assistant"}}',
                    'data: {"type":"response.output_text.delta","delta":"Hi"}',
                    (
                        'data: {"type":"response.completed","response":{"status":"completed",'
                        '"usage":{"input_tokens":1,"output_tokens":1,"total_tokens":2,'
                        '"input_tokens_details":{"cached_tokens":0}}}}'
                    ),
                ]
            ),
        ]
    )
    request = _FakeRequest(
        {
            "model": "gpt-5.1",
            "messages": [{"role": "user", "content": "Hello"}],
            "stream": True,
        },
        {"upstream_session": session},
    )

    monkeypatch.setattr("codex_proxy.server._handlers.ensure_credentials", _fake_credentials)
    monkeypatch.setattr("codex_proxy.server.web.StreamResponse", _FakeStreamResponse)

    response = await handle_chat_completions(request)

    assert isinstance(response, _FakeStreamResponse)
    assert session.calls == 2
    body = b"".join(response.writes).decode()
    assert '"content": "Hi"' in body
    assert body.count("data: [DONE]") == 1


@pytest.mark.asyncio
async def test_handle_chat_completions_retries_transient_upstream_error_event(monkeypatch) -> None:
    session = _FakeSession(
        [
            _FakeUpstreamLines(
                [
                    (
                        'data: {"type":"error","error":{"type":"service_unavailable",'
                        '"message":"An error occurred while processing your request. Please retry."}}'
                    ),
                ]
            ),
            _FakeUpstreamLines(
                [
                    'data: {"type":"response.output_item.added","item":{"type":"message","role":"assistant"}}',
                    'data: {"type":"response.output_text.delta","delta":"Recovered"}',
                    (
                        'data: {"type":"response.completed","response":{"status":"completed",'
                        '"usage":{"input_tokens":1,"output_tokens":1,"total_tokens":2,'
                        '"input_tokens_details":{"cached_tokens":0}}}}'
                    ),
                ]
            ),
        ]
    )
    request = _FakeRequest(
        {
            "model": "gpt-5.1",
            "messages": [{"role": "user", "content": "Hello"}],
            "stream": True,
        },
        {"upstream_session": session},
    )

    monkeypatch.setattr("codex_proxy.server._handlers.ensure_credentials", _fake_credentials)
    monkeypatch.setattr("codex_proxy.server.web.StreamResponse", _FakeStreamResponse)

    response = await handle_chat_completions(request)

    assert isinstance(response, _FakeStreamResponse)
    assert session.calls == 2
    body = b"".join(response.writes).decode()
    assert '"content": "Recovered"' in body
    assert '"type": "error"' not in body
    assert body.count("data: [DONE]") == 1


@pytest.mark.asyncio
async def test_handle_responses_stream_writes_sse_error_after_upstream_reset(monkeypatch) -> None:
    stream_error = _FakeRequestError(
        "Failed to perform, curl: (35) Recv failure: Connection reset by peer",
        35,
    )
    session = _FakeSession(
        [
            _FakeUpstreamContent(
                [
                    b'data: {"type":"response.output_text.delta","delta":"hi"}\n\n',
                    stream_error,
                ]
            )
        ]
    )
    request = _FakeRequest(
        {
            "model": "gpt-5.3-codex",
            "input": "hi",
            "stream": True,
        },
        {"upstream_session": session},
    )

    monkeypatch.setattr("codex_proxy.server._handlers.ensure_credentials", _fake_credentials)
    monkeypatch.setattr("codex_proxy.server.web.StreamResponse", _FakeStreamResponse)

    response = await handle_responses(request)

    assert isinstance(response, _FakeStreamResponse)
    body = b"".join(response.writes).decode()
    assert (
        '"type":"response.output_text.delta"' in body
        or '"type": "response.output_text.delta"' in body
    )
    assert '"type": "error"' in body
    assert "connection_error" in body
    assert body.endswith("data: [DONE]\n\n")


@pytest.mark.asyncio
async def test_handle_messages_streams_anthropic_events(monkeypatch) -> None:
    session = _FakeSession(
        [
            _FakeUpstreamLines(
                [
                    'data: {"type":"response.output_item.added","item":{"type":"message","id":"msg_1","role":"assistant"}}',
                    'data: {"type":"response.output_text.delta","delta":"Hello"}',
                    'data: {"type":"response.output_item.added","item":{"type":"function_call","id":"fc_1","call_id":"fc_1","name":"lookup"}}',
                    'data: {"type":"response.function_call_arguments.delta","item_id":"fc_1","delta":"{\\"q\\":\\"Ping\\"}"}',
                    'data: {"type":"response.completed","response":{"status":"completed","usage":{"input_tokens":2,"output_tokens":4}}}',
                ]
            )
        ]
    )
    request = _FakeRequest(
        {
            "model": "claude-sonnet-4-5",
            "messages": [{"role": "user", "content": [{"type": "text", "text": "Ping"}]}],
            "stream": True,
        },
        {"upstream_session": session},
    )

    monkeypatch.setattr("codex_proxy.server._handlers.ensure_credentials", _fake_credentials)
    monkeypatch.setattr("codex_proxy.server.web.StreamResponse", _FakeStreamResponse)

    response = await handle_messages(request)

    assert isinstance(response, _FakeStreamResponse)
    body = b"".join(response.writes).decode()
    assert "event: message_start" in body
    assert '"type": "text_delta"' in body
    assert '"type": "tool_use"' in body
    assert "event: message_stop" in body


@pytest.mark.asyncio
async def test_handle_messages_nonstream_upstream_http_error_uses_anthropic_shape(
    monkeypatch,
) -> None:
    session = _FakeSession([_FakeUpstreamContent([b"model not found"], status_code=404)])
    request = _FakeRequest(
        {
            "model": "claude-sonnet-4-5",
            "messages": [{"role": "user", "content": [{"type": "text", "text": "Ping"}]}],
            "stream": False,
        },
        {"upstream_session": session},
    )

    monkeypatch.setattr("codex_proxy.server._handlers.ensure_credentials", _fake_credentials)
    monkeypatch.setattr("codex_proxy.server.web.json_response", _FakeJsonResponse)

    response = await handle_messages(request)

    assert response.status == 404
    assert response.data == {
        "type": "error",
        "error": {
            "type": "upstream_error",
            "message": "model not found",
        },
    }


@pytest.mark.asyncio
async def test_handle_count_tokens_returns_estimate(monkeypatch) -> None:
    request = _FakeRequest(
        {
            "messages": [{"role": "user", "content": [{"type": "text", "text": "Hello"}]}],
            "system": "Be careful.",
        },
        {"upstream_session": None},
    )

    monkeypatch.setattr("codex_proxy.server.web.json_response", _FakeJsonResponse)

    response = await handle_count_tokens(request)

    assert response.status == 200
    assert response.data["input_tokens"] > 0


@pytest.mark.asyncio
async def test_handle_chat_completions_streams_success(monkeypatch) -> None:
    session = _FakeSession(
        [
            _FakeUpstreamLines(
                [
                    'data: {"type":"response.output_item.added","item":{"type":"message","id":"m","role":"assistant"}}',
                    'data: {"type":"response.output_text.delta","delta":"Hi"}',
                    'data: {"type":"response.completed","response":{"status":"completed","usage":{"input_tokens":1,"output_tokens":1}}}',
                    "data: [DONE]",
                ]
            )
        ]
    )
    request = _FakeRequest(
        {"model": "gpt-5.1", "messages": [{"role": "user", "content": "Hi"}], "stream": True},
        {"upstream_session": session},
    )

    monkeypatch.setattr("codex_proxy.server._handlers.ensure_credentials", _fake_credentials)
    monkeypatch.setattr("codex_proxy.server.web.StreamResponse", _FakeStreamResponse)

    response = await handle_chat_completions(request)

    assert isinstance(response, _FakeStreamResponse)
    body = b"".join(response.writes).decode()
    assert '"content": "Hi"' in body
    assert "data: [DONE]" in body


@pytest.mark.asyncio
async def test_handle_chat_completions_nonstream_aggregates(monkeypatch) -> None:
    session = _FakeSession(
        [
            _FakeUpstreamLines(
                [
                    'data: {"type":"response.output_item.added","item":{"type":"message","id":"m","role":"assistant"}}',
                    'data: {"type":"response.output_text.delta","delta":"Hello"}',
                    'data: {"type":"response.completed","response":{"status":"completed","usage":{"input_tokens":1,"output_tokens":1}}}',
                ]
            )
        ]
    )
    request = _FakeRequest(
        {"model": "gpt-5.1", "messages": [{"role": "user", "content": "Hi"}], "stream": False},
        {"upstream_session": session},
    )

    monkeypatch.setattr("codex_proxy.server._handlers.ensure_credentials", _fake_credentials)
    monkeypatch.setattr("codex_proxy.server.web.json_response", _FakeJsonResponse)

    response = await handle_chat_completions(request)

    assert response.status == 200
    assert response.data["choices"][0]["message"]["content"] == "Hello"


@pytest.mark.asyncio
async def test_handle_responses_streams_passthrough(monkeypatch) -> None:
    session = _FakeSession([_FakeUpstreamContent([b"chunk-a", b"chunk-b"])])
    request = _FakeRequest(
        {"model": "gpt-5.1", "input": "Hi", "stream": True},
        {"upstream_session": session},
    )

    monkeypatch.setattr("codex_proxy.server._handlers.ensure_credentials", _fake_credentials)
    monkeypatch.setattr("codex_proxy.server.web.StreamResponse", _FakeStreamResponse)

    response = await handle_responses(request)

    assert isinstance(response, _FakeStreamResponse)
    assert b"".join(response.writes) == b"chunk-achunk-b"


@pytest.mark.asyncio
async def test_handle_responses_nonstream_returns_completed(monkeypatch) -> None:
    session = _FakeSession(
        [
            _FakeUpstreamLines(
                [
                    'data: {"type":"response.completed","response":{"id":"resp_1","status":"completed"}}',
                    "data: [DONE]",
                ]
            )
        ]
    )
    request = _FakeRequest(
        {"model": "gpt-5.1", "input": "Hi", "stream": False},
        {"upstream_session": session},
    )

    monkeypatch.setattr("codex_proxy.server._handlers.ensure_credentials", _fake_credentials)
    monkeypatch.setattr("codex_proxy.server.web.json_response", _FakeJsonResponse)

    response = await handle_responses(request)

    assert response.status == 200
    assert response.data == {"id": "resp_1", "status": "completed"}


@pytest.mark.asyncio
async def test_handle_chat_completions_upstream_http_error(monkeypatch) -> None:
    session = _FakeSession([_FakeUpstreamContent([b"boom"], status_code=500)])
    request = _FakeRequest(
        {"model": "gpt-5.1", "messages": [{"role": "user", "content": "Hi"}], "stream": False},
        {"upstream_session": session},
    )

    monkeypatch.setattr("codex_proxy.server._handlers.ensure_credentials", _fake_credentials)
    monkeypatch.setattr("codex_proxy.server.web.json_response", _FakeJsonResponse)

    response = await handle_chat_completions(request)

    assert response.status == 500
    assert response.data["error"]["type"] == "upstream_error"


@pytest.mark.asyncio
async def test_handle_messages_nonstream_returns_built_response(monkeypatch) -> None:
    session = _FakeSession(
        [
            _FakeUpstreamLines(
                [
                    'data: {"type":"response.output_item.added","item":{"type":"message","id":"m","role":"assistant"}}',
                    'data: {"type":"response.output_text.delta","delta":"Hi there"}',
                    'data: {"type":"response.completed","response":{"status":"completed","usage":{"input_tokens":1,"output_tokens":2}}}',
                ]
            )
        ]
    )
    request = _FakeRequest(
        {
            "model": "claude-sonnet-4-5",
            "messages": [{"role": "user", "content": [{"type": "text", "text": "Ping"}]}],
            "stream": False,
        },
        {"upstream_session": session},
    )

    monkeypatch.setattr("codex_proxy.server._handlers.ensure_credentials", _fake_credentials)
    monkeypatch.setattr("codex_proxy.server.web.json_response", _FakeJsonResponse)

    response = await handle_messages(request)

    assert response.status == 200
    assert response.data["type"] == "message"
    assert response.data["content"][0]["text"] == "Hi there"


@pytest.mark.asyncio
async def test_handle_responses_upstream_error_passes_json_body(monkeypatch) -> None:
    session = _FakeSession([_FakeUpstreamContent([b'{"error":"nope"}'], status_code=400)])
    request = _FakeRequest(
        {"model": "gpt-5.1", "input": "Hi", "stream": False},
        {"upstream_session": session},
    )

    monkeypatch.setattr("codex_proxy.server._handlers.ensure_credentials", _fake_credentials)
    monkeypatch.setattr("codex_proxy.server.web.json_response", _FakeJsonResponse)

    response = await handle_responses(request)

    assert response.status == 400
    assert response.data == {"error": "nope"}
