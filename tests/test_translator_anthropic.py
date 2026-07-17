"""Coverage for the Anthropic->Responses conversion helpers."""

from codex_proxy.translator import anthropic_messages_to_responses, chat_to_responses


def test_anthropic_full_payload_conversion() -> None:
    request = {
        "model": "claude-sonnet-4",
        "system": [{"type": "text", "text": "be terse"}, {"type": "text", "text": "no fluff"}],
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "look at these"},
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"},
                    },
                    {"type": "image", "source": {"type": "url", "url": "https://x/y.png"}},
                    {"type": "tool_result", "tool_use_id": "abc", "content": "42"},
                ],
            },
            {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "thinking..."},
                    {"type": "thinking", "thinking": "hmm"},
                    {"type": "tool_use", "id": "t1", "name": "calc", "input": {"x": 1}},
                ],
            },
        ],
        "tools": [{"name": "calc", "description": "adds", "input_schema": {"type": "object"}}],
        "tool_choice": {"type": "tool", "name": "calc"},
        "thinking": {"type": "enabled", "budget_tokens": 20000},
    }

    body = anthropic_messages_to_responses(request)

    assert body["model"] == "gpt-5.3-codex"  # claude-sonnet alias
    assert body["instructions"] == "be terse\n\nno fluff"
    assert body["reasoning"] == {"effort": "high"}
    assert body["tool_choice"] == {"type": "function", "name": "calc"}
    assert any(item.get("type") == "function_call_output" for item in body["input"])
    assert any(item.get("type") == "function_call" for item in body["input"])


def test_anthropic_tool_choice_and_thinking_variants() -> None:
    def convert(tool_choice: object, thinking: object) -> dict:
        return anthropic_messages_to_responses(
            {
                "model": "claude-haiku",
                "messages": [{"role": "user", "content": "hi"}],
                "tools": [{"name": "t"}],
                "tool_choice": tool_choice,
                "thinking": thinking,
            }
        )

    assert convert({"type": "any"}, {"type": "adaptive"})["tool_choice"] == "required"
    assert convert({"type": "none"}, {"type": "enabled", "budget_tokens": 1000})["tool_choice"] == (
        "none"
    )
    assert convert(None, {"type": "disabled"}).get("reasoning") is None
    low = convert({"type": "auto"}, {"type": "enabled", "budgetTokens": 1000})
    assert low["reasoning"] == {"effort": "low"}


def test_chat_to_responses_with_tools_and_image() -> None:
    body = chat_to_responses(
        {
            "model": "vllm/gpt-5.1",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "hi"},
                        {"type": "image_url", "image_url": {"url": "https://x", "detail": "low"}},
                    ],
                },
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"id": "1", "function": {"name": "f", "arguments": "{}"}},
                    ],
                },
                {"role": "tool", "tool_call_id": "1", "content": "ok"},
            ],
            "tools": [{"type": "function", "function": {"name": "f", "parameters": {}}}],
            "reasoning_effort": "high",
        }
    )
    assert body["model"] == "gpt-5.1"
    assert body["reasoning"] == {"effort": "high"}
    assert body["tools"][0]["name"] == "f"
    assert any(i.get("type") == "function_call_output" for i in body["input"])
