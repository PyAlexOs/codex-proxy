"""`status` command: show current authentication status."""

import time
from datetime import datetime, timezone

import typer

from codex_proxy.cli._app import app


@app.command()
def status() -> None:
    """Show current authentication status."""
    from codex_proxy.auth import load_credentials

    credentials = load_credentials()
    if credentials is None:
        typer.echo("Not logged in. Run 'codex-proxy login' to authenticate.")
        return

    account_id = credentials.get("account_id", "unknown")
    expires_at = credentials.get("expires_at", 0)
    remaining = expires_at - time.time()
    expires_str = datetime.fromtimestamp(expires_at, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S UTC"
    )

    typer.echo(f"Account ID: {account_id}")
    typer.echo(f"Expires at: {expires_str}")
    if remaining > 0:
        minutes = int(remaining // 60)
        typer.echo(f"Status:     valid ({minutes} min remaining)")
    else:
        has_refresh = bool(credentials.get("refresh_token"))
        if has_refresh:
            typer.echo("Status:     expired (will auto-refresh on next request)")
        else:
            typer.echo("Status:     expired (no refresh token, run 'codex-proxy login')")
    typer.echo("Usage:      use 'codex-proxy accounts' to see usage per account")
