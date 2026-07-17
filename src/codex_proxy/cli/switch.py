"""`switch` command: change the active account."""

import asyncio

import typer

from codex_proxy.accounts import (
    activate_account,
    find_account_record,
    list_accounts,
    load_registry,
)
from codex_proxy.cli._app import app
from codex_proxy.cli._render import _account_plan, _display_name, _print_accounts_table
from codex_proxy.cli._usage import _refresh_account_usage, _refresh_usage_rows
from codex_proxy.usage import format_credits, format_window


@app.command()
def switch(query: str | None = typer.Argument(None)) -> None:
    """Switch the active account."""
    registry, accounts = list_accounts()
    if not accounts:
        typer.echo("No saved accounts. Run 'codex-proxy login' first.")
        return
    if not query:
        typer.echo("Saved accounts:")
        rows = asyncio.run(_refresh_usage_rows(accounts, registry.get("active_account_id")))
        registry = load_registry()
        _print_accounts_table(registry, rows)
        return

    _, selected_record = find_account_record(registry, query)
    if selected_record is None:
        typer.echo(f"No account id matches '{query}'.")
        rows = asyncio.run(_refresh_usage_rows(accounts, registry.get("active_account_id")))
        _print_accounts_table(registry, rows)
        typer.echo("Use one of the account ids shown above.", err=True)
        raise typer.Exit(code=1)

    selected = activate_account(selected_record["account_id"])
    refreshed, usage, error = asyncio.run(_refresh_account_usage(selected, selected["account_id"]))
    typer.echo(f"Active account: {_display_name(refreshed)}")
    typer.echo(f"Account ID: {refreshed['account_id']}")
    typer.echo(f"Plan: {_account_plan(refreshed, usage)}")
    typer.echo(format_window("5h", (usage or {}).get("primary")))
    typer.echo(format_window("Weekly", (usage or {}).get("secondary")))
    typer.echo(format_credits((usage or {}).get("credits")))
    if error:
        typer.echo(f"Usage lookup warning: {error}")
