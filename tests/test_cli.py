"""Tests for the Typer CLI commands."""

import time

from typer.testing import CliRunner

from codex_proxy import cli

runner = CliRunner()


def test_help_lists_all_commands():
    result = runner.invoke(cli.app, ["--help"])
    assert result.exit_code == 0
    for command in ("login", "serve", "status", "accounts", "switch"):
        assert command in result.output


def test_status_not_logged_in(monkeypatch):
    monkeypatch.setattr("codex_proxy.auth.load_credentials", lambda: None)
    result = runner.invoke(cli.app, ["status"])
    assert result.exit_code == 0
    assert "Not logged in" in result.output


def test_status_valid_token(monkeypatch):
    monkeypatch.setattr(
        "codex_proxy.auth.load_credentials",
        lambda: {
            "account_id": "acct-123",
            "expires_at": time.time() + 3600,
            "refresh_token": "r",
        },
    )
    result = runner.invoke(cli.app, ["status"])
    assert result.exit_code == 0
    assert "Account ID: acct-123" in result.output
    assert "valid" in result.output


def test_status_expired_without_refresh_token(monkeypatch):
    monkeypatch.setattr(
        "codex_proxy.auth.load_credentials",
        lambda: {"account_id": "acct-123", "expires_at": time.time() - 10},
    )
    result = runner.invoke(cli.app, ["status"])
    assert result.exit_code == 0
    assert "no refresh token" in result.output


def test_accounts_empty(monkeypatch):
    monkeypatch.setattr("codex_proxy.cli.accounts.list_accounts", lambda: ({}, []))
    result = runner.invoke(cli.app, ["accounts"])
    assert result.exit_code == 0
    assert "No saved accounts" in result.output


def test_switch_no_accounts(monkeypatch):
    monkeypatch.setattr("codex_proxy.cli.switch.list_accounts", lambda: ({}, []))
    result = runner.invoke(cli.app, ["switch"])
    assert result.exit_code == 0
    assert "No saved accounts" in result.output


def test_switch_unknown_account_id_exits_nonzero(monkeypatch):
    registry = {"active_account_id": "acct-1"}
    accounts = [{"account_id": "acct-1"}]
    monkeypatch.setattr("codex_proxy.cli.switch.list_accounts", lambda: (registry, accounts))
    monkeypatch.setattr(
        "codex_proxy.cli.switch.find_account_record", lambda reg, query: (None, None)
    )

    async def fake_rows(records, active):
        return [(accounts[0], None, None)]

    monkeypatch.setattr("codex_proxy.cli.switch._refresh_usage_rows", fake_rows)
    result = runner.invoke(cli.app, ["switch", "nope"])
    assert result.exit_code == 1
    assert "No account id matches" in result.output


def test_login_saves_account(monkeypatch):
    async def fake_login():
        return {"account_id": "acct-123", "label": "me@example.com"}

    monkeypatch.setattr("codex_proxy.auth.login", fake_login)
    monkeypatch.setattr(
        "codex_proxy.cli.login.upsert_account",
        lambda credentials, activate: {"label": credentials["label"]},
    )
    result = runner.invoke(cli.app, ["login"])
    assert result.exit_code == 0
    assert "Saved account: me@example.com" in result.output


def test_serve_starts_server(monkeypatch):
    calls: list[tuple[str, int]] = []
    monkeypatch.setattr(
        "codex_proxy.server.run_server", lambda host, port: calls.append((host, port))
    )
    result = runner.invoke(cli.app, ["serve", "-p", "1234"])
    assert result.exit_code == 0
    assert calls == [("0.0.0.0", 1234)]
