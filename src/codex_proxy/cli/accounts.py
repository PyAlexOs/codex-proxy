"""`accounts` command: list stored accounts and show usage."""

import asyncio

import typer

from codex_proxy.accounts import list_accounts, load_registry, remove_account
from codex_proxy.cli._app import app
from codex_proxy.cli._render import _display_name, _print_accounts_table
from codex_proxy.cli._usage import _refresh_usage_rows


@app.command("accounts")
def accounts_command(
    remove: str | None = typer.Option(
        None, "--remove", help="Delete one saved account by account id"
    ),
) -> None:
    """List stored accounts and show usage."""
    registry, accounts = list_accounts()
    if not accounts:
        typer.echo("No saved accounts. Run 'codex-proxy login' first.")
        return

    if remove:
        removed, new_active = remove_account(remove)
        typer.echo(f"Removed account: {_display_name(removed)}")
        if new_active:
            typer.echo(f"Now active: {_display_name(new_active)}")
        registry, accounts = list_accounts()
        if not accounts:
            return

    rows = asyncio.run(_refresh_usage_rows(accounts, registry.get("active_account_id")))
    registry = load_registry()
    _print_accounts_table(registry, rows)
    typer.echo("")
    typer.echo("'*' marks the active account. Use 'switch <account_id>' to change it.")
