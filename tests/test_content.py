"""Direct tests for the translator content-part helpers."""

from codex_proxy.translator._content import (
    _anthropic_image_to_input_image,
    _extract_text,
    _extract_tool_result_output,
    _to_input_content,
)


def test_extract_text_variants() -> None:
    assert _extract_text("plain") == "plain"
    assert _extract_text([{"type": "text", "text": "a"}, {"type": "output_text", "text": "b"}]) == (
        "a\nb"
    )
    assert _extract_text(123) == "123"
    assert _extract_text(None) == ""


def test_to_input_content_handles_images() -> None:
    parts = _to_input_content(
        [
            {"type": "text", "text": "hi"},
            {"type": "image_url", "image_url": "https://x"},
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "Q"}},
        ]
    )
    kinds = [p["type"] for p in parts]
    assert kinds == ["input_text", "input_image", "input_image"]


def test_anthropic_image_variants() -> None:
    assert _anthropic_image_to_input_image({"source": "bad"}) is None
    assert _anthropic_image_to_input_image({"source": {"type": "url", "url": ""}}) is None
    url_img = _anthropic_image_to_input_image({"source": {"type": "url", "url": "https://x"}})
    assert url_img == {"type": "input_image", "image_url": "https://x"}


def test_extract_tool_result_output_variants() -> None:
    assert _extract_tool_result_output("done") == "done"
    assert _extract_tool_result_output([{"type": "text", "text": "x"}]) == "x"
    assert _extract_tool_result_output({"k": "v"}) == '{"k": "v"}'
    assert _extract_tool_result_output(None) == ""
