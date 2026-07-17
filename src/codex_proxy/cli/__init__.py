"""CLI entry point for codex-proxy (Typer app assembled from command modules)."""

from codex_proxy.cli import accounts, login, serve, status, switch
from codex_proxy.cli._app import app, main

__all__ = ["accounts", "app", "login", "main", "serve", "status", "switch"]
