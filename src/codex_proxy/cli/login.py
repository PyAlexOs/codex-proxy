"""`login` command: authenticate with ChatGPT via OAuth PKCE."""

import asyncio

import typer

from codex_proxy.accounts import upsert_account
from codex_proxy.cli._app import app


@app.command()
def login(
    with_device_code: bool = typer.Option(
        False, "--with-device-code", help="Show a link and code to sign in from any browser."
    ),
) -> None:
    """Authenticate with ChatGPT via browser or device code."""
    from codex_proxy.auth import login as do_login, login_with_device_code

    try:
        credentials = asyncio.run(login_with_device_code() if with_device_code else do_login())
    except Exception as exc:
        typer.echo(str(exc) or "Login timed out. Run the login command again.", err=True)
        raise typer.Exit(code=1) from exc
    record = upsert_account(credentials, activate=True)
    typer.echo(f"Saved account: {record['label']}")
