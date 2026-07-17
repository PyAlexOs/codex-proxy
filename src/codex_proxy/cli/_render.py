"""Rendering helpers for the account listing and usage tables."""

from datetime import datetime, timezone
from typing import Any

import typer

from codex_proxy.usage import remaining_percent


def _display_name(record: dict[str, Any]) -> str:
    label = record.get("label")
    email = record.get("email")
    account_id = record.get("account_id")
    if label and email and label != email:
        return f"{label} ({email})"
    return label or email or account_id or "unknown"


def _account_plan(record: dict[str, Any], usage: dict[str, Any] | None) -> str:
    if usage and isinstance(usage.get("plan_type"), str):
        return usage["plan_type"]
    cached = record.get("last_usage")
    if isinstance(cached, dict) and isinstance(cached.get("plan_type"), str):
        return cached["plan_type"]
    return "-"


def _format_compact_window(window: dict[str, Any] | None) -> str:
    remaining = remaining_percent(window)
    if remaining is None:
        return "-"
    reset_at = window.get("reset_at")
    if isinstance(reset_at, int):
        reset_str = datetime.fromtimestamp(reset_at, tz=timezone.utc).strftime("%m-%d %H:%M")
        return f"{remaining}% ({reset_str} UTC)"
    return f"{remaining}%"


def _print_accounts_table(
    registry: dict[str, Any],
    rows: list[tuple[dict[str, Any], dict[str, Any] | None, str | None]],
) -> None:
    active_account_id = registry.get("active_account_id")
    rendered_rows = []
    for record, usage, error in rows:
        rendered_rows.append(
            {
                "marker": "*" if record.get("account_id") == active_account_id else " ",
                "account_id": record.get("account_id") or "-",
                "account": _display_name(record),
                "plan": _account_plan(record, usage),
                "five_hour": _format_compact_window((usage or {}).get("primary")),
                "weekly": _format_compact_window((usage or {}).get("secondary")),
                "error": error,
            }
        )

    id_width = max(len("ACCOUNT ID"), *(len(row["account_id"]) for row in rendered_rows))
    account_width = max(len("ACCOUNT"), *(len(row["account"]) for row in rendered_rows))
    plan_width = max(len("PLAN"), *(len(row["plan"]) for row in rendered_rows))
    five_width = max(len("5H"), *(len(row["five_hour"]) for row in rendered_rows))
    weekly_width = max(len("WEEKLY"), *(len(row["weekly"]) for row in rendered_rows))

    typer.echo(
        f"  {'ACCOUNT ID'.ljust(id_width)}  {'ACCOUNT'.ljust(account_width)}  "
        f"{'PLAN'.ljust(plan_width)}  "
        f"{'5H'.ljust(five_width)}  {'WEEKLY'.ljust(weekly_width)}"
    )
    for row in rendered_rows:
        typer.echo(
            f"{row['marker']} {row['account_id'].ljust(id_width)}  "
            f"{row['account'].ljust(account_width)}  {row['plan'].ljust(plan_width)}  "
            f"{row['five_hour'].ljust(five_width)}  {row['weekly'].ljust(weekly_width)}"
        )
        if row["error"]:
            typer.echo(f"    usage unavailable: {row['error']}")
