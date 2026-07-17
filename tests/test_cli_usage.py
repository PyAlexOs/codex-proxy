"""Tests for the CLI async usage-refresh helpers."""

import asyncio

from codex_proxy.cli import _usage
from codex_proxy.usage import UsageLookupError


def _patch_common(monkeypatch, usage_result=None, usage_error=None) -> None:
    async def fake_ensure(path):
        return {"access_token": "t", "account_id": "acct-1"}

    async def fake_fetch(credentials):
        if usage_error is not None:
            raise usage_error
        return usage_result

    monkeypatch.setattr("codex_proxy.auth.ensure_credentials", fake_ensure)
    monkeypatch.setattr(_usage, "account_credentials_path", lambda account_id: "path")
    monkeypatch.setattr(_usage, "fetch_usage", fake_fetch)
    monkeypatch.setattr(_usage, "update_account_usage", lambda account_id, usage: None)


def test_refresh_account_usage_success(monkeypatch) -> None:
    record = {"account_id": "acct-1", "label": "me"}
    _patch_common(monkeypatch, usage_result={"plan_type": "pro"})
    monkeypatch.setattr(_usage, "upsert_account", lambda credentials, label, activate: record)
    monkeypatch.setattr(_usage, "load_registry", lambda: {"active_account_id": "acct-1"})
    monkeypatch.setattr(_usage, "find_account_record", lambda reg, account_id: (0, record))

    refreshed, usage, error = asyncio.run(_usage._refresh_account_usage(record, "acct-1"))
    assert refreshed == record
    assert usage == {"plan_type": "pro"}
    assert error is None


def test_refresh_account_usage_handles_lookup_error(monkeypatch) -> None:
    record = {"account_id": "acct-1", "label": "me", "last_usage": {"plan_type": "cached"}}
    _patch_common(monkeypatch, usage_error=UsageLookupError("boom"))
    monkeypatch.setattr(_usage, "upsert_account", lambda credentials, label, activate: record)

    refreshed, usage, error = asyncio.run(_usage._refresh_account_usage(record, "acct-1"))
    assert usage == {"plan_type": "cached"}
    assert error == "boom"


def test_refresh_usage_rows_gathers(monkeypatch) -> None:
    async def fake_one(record, active):
        return (record, {"plan_type": "pro"}, None)

    monkeypatch.setattr(_usage, "_refresh_account_usage", fake_one)
    rows = asyncio.run(_usage._refresh_usage_rows([{"account_id": "a"}, {"account_id": "b"}], "a"))
    assert len(rows) == 2
