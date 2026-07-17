"""Async helpers that refresh per-account credentials and usage snapshots."""

import asyncio
from typing import Any

from codex_proxy.accounts import (
    account_credentials_path,
    find_account_record,
    load_registry,
    update_account_usage,
    upsert_account,
)
from codex_proxy.usage import UsageLookupError, fetch_usage


async def _refresh_account_usage(
    record: dict[str, Any], active_account_id: str | None
) -> tuple[dict[str, Any], dict[str, Any] | None, str | None]:
    from codex_proxy.auth import ensure_credentials

    account_id = record["account_id"]
    credentials = await ensure_credentials(account_credentials_path(account_id))
    refreshed = upsert_account(
        credentials,
        label=record.get("label"),
        activate=account_id == active_account_id,
    )

    try:
        usage = await fetch_usage(credentials)
    except UsageLookupError as exc:
        usage = refreshed.get("last_usage")
        return refreshed, usage, str(exc)

    update_account_usage(account_id, usage)
    latest_registry = load_registry()
    _, latest_record = find_account_record(latest_registry, account_id)
    return latest_record or refreshed, usage, None


async def _refresh_usage_rows(
    records: list[dict[str, Any]], active_account_id: str | None
) -> list[tuple[dict[str, Any], dict[str, Any] | None, str | None]]:
    return await asyncio.gather(
        *(_refresh_account_usage(record, active_account_id) for record in records)
    )
