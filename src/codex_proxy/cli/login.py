"""`login` command: authenticate with ChatGPT via OAuth PKCE."""

import asyncio

import typer

from codex_proxy.accounts import upsert_account
from codex_proxy.cli._app import app


@app.command()
def login() -> None:
    """Authenticate with ChatGPT via OAuth PKCE."""
    from codex_proxy.auth import login as do_login

    try:
        credentials = asyncio.run(do_login())
    except Exception as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    record = upsert_account(credentials, activate=True)
    typer.echo(f"Saved account: {record['label']}")
