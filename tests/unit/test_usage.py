"""Tests for usage parsing helpers."""

import asyncio

from codex_proxy.usage import (
    fetch_usage,
    format_credits,
    format_window,
    parse_usage_payload,
    remaining_percent,
)


def test_parse_usage_payload_extracts_windows_and_credits() -> None:
    payload = {
        "plan_type": "plus",
        "credits": {
            "has_credits": True,
            "unlimited": False,
            "balance": "$12.34",
        },
        "rate_limit": {
            "primary_window": {
                "used_percent": 24.5,
                "limit_window_seconds": 18000,
                "reset_at": 1710000000,
            },
            "secondary_window": {
                "used_percent": 80,
                "limit_window_seconds": 604800,
                "reset_at": 1710600000,
            },
        },
    }

    usage = parse_usage_payload(payload)

    assert usage == {
        "plan_type": "plus",
        "primary": {
            "used_percent": 24.5,
            "window_minutes": 300,
            "reset_at": 1710000000,
        },
        "secondary": {
            "used_percent": 80.0,
            "window_minutes": 10080,
            "reset_at": 1710600000,
        },
        "credits": {
            "has_credits": True,
            "unlimited": False,
            "balance": "$12.34",
        },
    }


def test_format_helpers_handle_missing_and_remaining() -> None:
    assert remaining_percent({"used_percent": 42}) == 58
    assert format_window("5h", None) == "5h: n/a"
    assert format_credits({"has_credits": True, "unlimited": True, "balance": None}) == (
        "Credits: unlimited"
    )


def test_parse_usage_payload_returns_none_for_empty_or_non_dict() -> None:
    assert parse_usage_payload({}) is None
    assert parse_usage_payload({"rate_limit": "nope", "credits": 5}) is None


def test_parse_usage_payload_drops_invalid_windows() -> None:
    usage = parse_usage_payload(
        {
            "plan_type": "pro",
            "rate_limit": {
                "primary_window": {"used_percent": "bad"},
                "secondary_window": "nope",
            },
        }
    )
    assert usage == {"plan_type": "pro", "primary": None, "secondary": None, "credits": None}


def test_remaining_percent_clamps_and_handles_none() -> None:
    assert remaining_percent(None) is None
    assert remaining_percent({"used_percent": 0}) == 100
    assert remaining_percent({"used_percent": 100}) == 0
    assert remaining_percent({"used_percent": 150}) == 0


def test_format_window_with_reset_at_renders_date() -> None:
    text = format_window("5h", {"used_percent": 10, "reset_at": 1710000000})
    assert text.startswith("5h: 90% left, resets ")
    assert "UTC" in text
    assert format_window("5h", {"used_percent": 10}).endswith("resets unknown")


def test_format_credits_variants() -> None:
    assert format_credits(None) == "Credits: n/a"
    assert format_credits({"balance": "$5"}) == "Credits: $5"
    assert format_credits({"has_credits": True}) == "Credits: available"
    assert format_credits({"has_credits": False}) == "Credits: none"


def test_fetch_usage_without_credentials_returns_none() -> None:
    assert asyncio.run(fetch_usage({})) is None
    assert asyncio.run(fetch_usage({"access_token": "t"})) is None
