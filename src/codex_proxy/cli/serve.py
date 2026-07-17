"""`serve` command: start the proxy server."""

import typer

from codex_proxy.cli._app import app
from codex_proxy.config import DEFAULT_HOST, DEFAULT_PORT


@app.command()
def serve(
    host: str = typer.Option(DEFAULT_HOST, "-h", "--host", help="Bind address"),
    port: int = typer.Option(DEFAULT_PORT, "-p", "--port", help="Listen port"),
) -> None:
    """Start the proxy server."""
    from codex_proxy.server import run_server

    run_server(host, port)
