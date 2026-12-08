"""Tests for the Typer CLI commands."""

import time

from typer.testing import CliRunner

from codex_proxy import cli

runner = CliRunner()


def test_help_lists_all_commands() -> None:
    result = runner.invoke(cli.app, ["--help"])
    assert result.exit_code == 0
    for command in ("login", "serve", "status", "accounts", "switch"):
        assert command in result.output


def test_status_not_logged_in(monkeypatch) -> None:
    monkeypatch.setattr("codex_proxy.auth.load_credentials", lambda: None)
    result = runner.invoke(cli.app, ["status"])
    assert result.exit_code == 0
    assert "Not logged in" in result.output


def test_status_valid_token(monkeypatch) -> None:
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


def test_status_expired_without_refresh_token(monkeypatch) -> None:
    monkeypatch.setattr(
        "codex_proxy.auth.load_credentials",
        lambda: {"account_id": "acct-123", "expires_at": time.time() - 10},
    )
    result = runner.invoke(cli.app, ["status"])
    assert result.exit_code == 0
    assert "no refresh token" in result.output


def test_accounts_empty(monkeypatch) -> None:
    monkeypatch.setattr("codex_proxy.cli.accounts.list_accounts", lambda: ({}, []))
    result = runner.invoke(cli.app, ["accounts"])
    assert result.exit_code == 0
    assert "No saved accounts" in result.output


def test_switch_no_accounts(monkeypatch) -> None:
    monkeypatch.setattr("codex_proxy.cli.switch.list_accounts", lambda: ({}, []))
    result = runner.invoke(cli.app, ["switch"])
    assert result.exit_code == 0
    assert "No saved accounts" in result.output


def test_switch_unknown_account_id_exits_nonzero(monkeypatch) -> None:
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


def test_login_saves_account(monkeypatch) -> None:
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


def test_serve_starts_server(monkeypatch) -> None:
    calls: list[tuple[str, int]] = []
    monkeypatch.setattr(
        "codex_proxy.server.run_server", lambda host, port: calls.append((host, port))
    )
    result = runner.invoke(cli.app, ["serve", "-p", "1234"])
    assert result.exit_code == 0
    assert calls == [("0.0.0.0", 1234)]


def test_login_with_device_code_saves_and_activates_account(monkeypatch) -> None:
    async def fake_device_login():
        return {"account_id": "acct-device", "label": "device@example.com"}

    saved = []

    def fake_upsert(credentials, activate):
        saved.append((credentials, activate))
        return {"label": credentials["label"]}

    monkeypatch.setattr("codex_proxy.auth.login_with_device_code", fake_device_login)
    monkeypatch.setattr("codex_proxy.cli.login.upsert_account", fake_upsert)
    result = runner.invoke(cli.app, ["login", "--with-device-code"])
    assert result.exit_code == 0
    assert "Saved account: device@example.com" in result.output
    assert saved == [({"account_id": "acct-device", "label": "device@example.com"}, True)]


def test_device_login_timeout_shows_clean_error(monkeypatch) -> None:
    async def fake_device_login():
        raise TimeoutError

    monkeypatch.setattr("codex_proxy.auth.login_with_device_code", fake_device_login)
    result = runner.invoke(cli.app, ["login", "--with-device-code"])
    assert result.exit_code == 1
    assert "Login timed out" in result.output


_REGISTRY = {"active_account_id": "acct-1"}
_RECORD = {"account_id": "acct-1", "label": "me", "email": "me@example.com"}
_USAGE = {
    "plan_type": "pro",
    "primary": {"used_percent": 10, "reset_at": 1710000000},
    "secondary": {"used_percent": 20},
    "credits": {"unlimited": True},
}


def test_accounts_lists_table(monkeypatch) -> None:
    monkeypatch.setattr("codex_proxy.cli.accounts.list_accounts", lambda: (_REGISTRY, [_RECORD]))
    monkeypatch.setattr("codex_proxy.cli.accounts.load_registry", lambda: _REGISTRY)

    async def fake_rows(records, active):
        return [(_RECORD, _USAGE, None)]

    monkeypatch.setattr("codex_proxy.cli.accounts._refresh_usage_rows", fake_rows)
    result = runner.invoke(cli.app, ["accounts"])
    assert result.exit_code == 0
    assert "acct-1" in result.output
    assert "pro" in result.output
    assert "active account" in result.output


def test_accounts_remove(monkeypatch) -> None:
    monkeypatch.setattr("codex_proxy.cli.accounts.list_accounts", lambda: (_REGISTRY, [_RECORD]))
    monkeypatch.setattr("codex_proxy.cli.accounts.load_registry", lambda: _REGISTRY)
    monkeypatch.setattr(
        "codex_proxy.cli.accounts.remove_account", lambda account_id: (_RECORD, None)
    )

    async def fake_rows(records, active):
        return [(_RECORD, _USAGE, None)]

    monkeypatch.setattr("codex_proxy.cli.accounts._refresh_usage_rows", fake_rows)
    result = runner.invoke(cli.app, ["accounts", "--remove", "acct-1"])
    assert result.exit_code == 0
    assert "Removed account" in result.output


def test_switch_activates_account(monkeypatch) -> None:
    monkeypatch.setattr("codex_proxy.cli.switch.list_accounts", lambda: (_REGISTRY, [_RECORD]))
    monkeypatch.setattr(
        "codex_proxy.cli.switch.find_account_record", lambda reg, query: (0, _RECORD)
    )
    monkeypatch.setattr("codex_proxy.cli.switch.activate_account", lambda account_id: _RECORD)

    async def fake_refresh(record, active):
        return (_RECORD, _USAGE, None)

    monkeypatch.setattr("codex_proxy.cli.switch._refresh_account_usage", fake_refresh)
    result = runner.invoke(cli.app, ["switch", "acct-1"])
    assert result.exit_code == 0
    assert "Active account:" in result.output
    assert "Plan: pro" in result.output


def test_switch_without_query_lists_accounts(monkeypatch) -> None:
    monkeypatch.setattr("codex_proxy.cli.switch.list_accounts", lambda: (_REGISTRY, [_RECORD]))
    monkeypatch.setattr("codex_proxy.cli.switch.load_registry", lambda: _REGISTRY)

    async def fake_rows(records, active):
        return [(_RECORD, _USAGE, None)]

    monkeypatch.setattr("codex_proxy.cli.switch._refresh_usage_rows", fake_rows)
    result = runner.invoke(cli.app, ["switch"])
    assert result.exit_code == 0
    assert "Saved accounts:" in result.output
