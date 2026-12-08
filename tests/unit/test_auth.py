"""Tests for OAuth login flow."""

import asyncio
import errno
import json
import time
from threading import Event
from typing import Self
from urllib.parse import parse_qs, urlparse

import pytest
from typer.testing import CliRunner

from codex_proxy import auth, cli


def test_start_callback_server_reports_busy_port_clearly(monkeypatch) -> None:
    def fake_http_server(server_address, handler_class):
        del server_address, handler_class
        raise OSError(errno.EADDRINUSE, "Address already in use")

    monkeypatch.setattr(auth, "_CallbackHTTPServer", fake_http_server)

    with pytest.raises(RuntimeError, match="1455"):
        auth._start_callback_server("expected-state")


def test_wait_for_callback_closes_server() -> None:
    class FakeServer:
        def __init__(self):
            self.shutdown_called = False
            self.server_close_called = False

        def serve_forever(self):
            return None

        def shutdown(self):
            self.shutdown_called = True

        def server_close(self):
            self.server_close_called = True

    server = FakeServer()
    auth._CallbackHandler.received = Event()
    auth._CallbackHandler.received.set()
    auth._CallbackHandler.error = None
    auth._CallbackHandler.auth_code = "test-code"

    assert auth._wait_for_callback(server) == "test-code"
    assert server.shutdown_called is True
    assert server.server_close_called is True


def test_login_uses_fixed_redirect_uri(monkeypatch) -> None:
    fake_server = object()
    opened_urls: list[str] = []
    saved_credentials: list[dict[str, object]] = []

    monkeypatch.setattr(auth, "_generate_pkce", lambda: ("verifier", "challenge"))
    monkeypatch.setattr(auth.secrets, "token_urlsafe", lambda _: "fixed-state")
    monkeypatch.setattr(auth, "_start_callback_server", lambda state: fake_server)
    monkeypatch.setattr(auth, "_wait_for_callback", lambda server: "test-code")
    monkeypatch.setattr(auth, "_open_browser", opened_urls.append)
    monkeypatch.setattr(auth, "save_credentials", saved_credentials.append)

    async def fake_exchange_code(code: str, code_verifier: str) -> dict[str, object]:
        assert code == "test-code"
        assert code_verifier == "verifier"
        return {
            "access_token": _jwt_with_account_id("acct-123"),
            "refresh_token": "refresh-token",
            "expires_in": 3600,
        }

    monkeypatch.setattr(auth, "_exchange_code", fake_exchange_code)

    credentials = asyncio.run(auth.login())

    redirect_uri = parse_qs(urlparse(opened_urls[0]).query)["redirect_uri"][0]
    assert redirect_uri == auth.REDIRECT_URI
    assert credentials["account_id"] == "acct-123"
    assert saved_credentials
    assert saved_credentials[0]["account_id"] == "acct-123"


def test_cli_login_shows_clean_error_without_traceback(monkeypatch) -> None:
    async def fake_login():
        raise RuntimeError("OAuth callback port 1455 is already in use.")

    monkeypatch.setattr("codex_proxy.auth.login", fake_login)

    result = CliRunner().invoke(cli.app, ["login"])

    assert result.exit_code == 1
    assert "OAuth callback port 1455 is already in use." in result.output
    assert "Traceback" not in result.output


def _jwt_with_account_id(account_id: str) -> str:
    payload = json.dumps(
        {"https://api.openai.com/auth": {"chatgpt_account_id": account_id}}
    ).encode("utf-8")
    encoded = auth.base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")
    return f"header.{encoded}.signature"


def test_extract_optional_claim_reads_and_ignores_bad_tokens() -> None:
    token = _jwt_with_account_id("acct-9")
    assert auth._extract_optional_claim(token, "chatgpt_account_id") is None  # nested claim
    assert auth._extract_optional_claim(None, "sub") is None
    assert auth._extract_optional_claim("not-a-jwt", "sub") is None


def test_build_credentials_from_token_response() -> None:
    token_response = {
        "access_token": _jwt_with_account_id("acct-77"),
        "refresh_token": "r",
        "expires_in": 3600,
    }
    creds = auth._build_credentials(token_response)
    assert creds["account_id"] == "acct-77"
    assert creds["refresh_token"] == "r"
    assert creds["expires_at"] > time.time()


def test_is_expired_true_and_false() -> None:
    assert auth.is_expired({"expires_at": time.time() - 10}) is True
    assert auth.is_expired({"expires_at": time.time() + 3600}) is False


def test_save_and_load_credentials_roundtrip(tmp_path) -> None:
    path = tmp_path / "creds.json"
    auth.save_credentials({"account_id": "acct-1"}, path)
    assert auth.load_credentials(path) == {"account_id": "acct-1"}
    assert auth.load_credentials(tmp_path / "missing.json") is None


def test_ensure_credentials_not_logged_in(monkeypatch) -> None:
    monkeypatch.setattr(auth, "load_credentials", lambda path: None)
    with pytest.raises(RuntimeError, match="Not logged in"):
        asyncio.run(auth.ensure_credentials())


def test_ensure_credentials_returns_valid(monkeypatch) -> None:
    creds = {"account_id": "acct-1", "expires_at": time.time() + 3600}
    monkeypatch.setattr(auth, "load_credentials", lambda path: creds)
    assert asyncio.run(auth.ensure_credentials()) == creds


def test_ensure_credentials_refreshes_expired(monkeypatch) -> None:
    expired = {"account_id": "old", "expires_at": time.time() - 10, "refresh_token": "r"}
    monkeypatch.setattr(auth, "load_credentials", lambda path: expired)
    monkeypatch.setattr(auth, "save_credentials", lambda credentials, path: None)

    async def fake_refresh(refresh_token: str) -> dict[str, object]:
        assert refresh_token == "r"
        return {"access_token": _jwt_with_account_id("acct-new"), "expires_in": 3600}

    monkeypatch.setattr(auth, "_refresh_token", fake_refresh)
    result = asyncio.run(auth.ensure_credentials())
    assert result["account_id"] == "acct-new"


def test_ensure_credentials_expired_without_refresh_raises(monkeypatch) -> None:
    monkeypatch.setattr(auth, "load_credentials", lambda path: {"expires_at": time.time() - 10})
    with pytest.raises(RuntimeError, match="no refresh token"):
        asyncio.run(auth.ensure_credentials())


def test_extract_account_id_missing_raises() -> None:
    payload = json.dumps({"https://api.openai.com/auth": {}}).encode("utf-8")
    encoded = auth.base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")
    with pytest.raises(ValueError, match="chatgpt_account_id"):
        auth.extract_account_id(f"header.{encoded}.signature")


def test_open_browser_uses_xdg_open(monkeypatch) -> None:
    calls: list[tuple] = []
    monkeypatch.setattr(auth.subprocess, "Popen", lambda *a, **k: calls.append(a))
    auth._open_browser("http://example/auth")
    assert calls


def test_open_browser_falls_back_to_webbrowser(monkeypatch) -> None:
    import webbrowser

    def raise_not_found(*a, **k):
        raise FileNotFoundError

    opened: list[str] = []
    monkeypatch.setattr(auth.subprocess, "Popen", raise_not_found)
    monkeypatch.setattr(webbrowser, "open", opened.append)
    auth._open_browser("http://example/auth")
    assert opened == ["http://example/auth"]


class _FakeAiohttpResponse:
    def __init__(self, status: int, data: dict) -> None:
        self.status = status
        self._data = data

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False

    async def json(self) -> dict:
        return self._data

    async def text(self) -> str:
        return "bad request"


class _FakeAiohttpSession:
    def __init__(self, response: _FakeAiohttpResponse) -> None:
        self._response = response

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False

    def post(
        self, url: str, data: dict | None = None, proxy: str | None = None, json: dict | None = None
    ):
        return self._response


def test_exchange_code_returns_tokens(monkeypatch) -> None:
    response = _FakeAiohttpResponse(200, {"access_token": "tok"})
    monkeypatch.setattr(auth.aiohttp, "ClientSession", lambda: _FakeAiohttpSession(response))
    result = asyncio.run(auth._exchange_code("code", "verifier"))
    assert result == {"access_token": "tok"}


def test_exchange_code_raises_on_error(monkeypatch) -> None:
    response = _FakeAiohttpResponse(400, {})
    monkeypatch.setattr(auth.aiohttp, "ClientSession", lambda: _FakeAiohttpSession(response))
    with pytest.raises(RuntimeError, match="Token exchange failed"):
        asyncio.run(auth._exchange_code("code", "verifier"))


def test_refresh_token_returns_tokens(monkeypatch) -> None:
    response = _FakeAiohttpResponse(200, {"access_token": "new"})
    monkeypatch.setattr(auth.aiohttp, "ClientSession", lambda: _FakeAiohttpSession(response))
    result = asyncio.run(auth._refresh_token("refresh"))
    assert result == {"access_token": "new"}


@pytest.mark.parametrize("code_key", ["user_code", "usercode"])
def test_device_login_polls_then_saves_credentials(monkeypatch, capsys, code_key) -> None:
    responses = iter(
        [
            _FakeAiohttpResponse(
                200, {"device_auth_id": "device-123", code_key: "ABCD-EFGH", "interval": "3"}
            ),
            _FakeAiohttpResponse(403, {}),
            _FakeAiohttpResponse(404, {}),
            _FakeAiohttpResponse(
                200, {"authorization_code": "device-code", "code_verifier": "device-verifier"}
            ),
        ]
    )
    requests = []
    sleeps = []
    saved = []

    class DeviceSession(_FakeAiohttpSession):
        def post(self, url, data=None, proxy=None, json=None):
            requests.append((url, json, proxy))
            return next(responses)

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    async def fake_exchange(code, verifier, redirect_uri):
        assert (code, verifier, redirect_uri) == (
            "device-code",
            "device-verifier",
            auth.DEVICE_REDIRECT_URI,
        )
        return {"access_token": _jwt_with_account_id("acct-device"), "refresh_token": "r"}

    monkeypatch.setattr(auth.aiohttp, "ClientSession", lambda: DeviceSession(None))
    monkeypatch.setattr(auth, "_get_proxy", lambda: "http://proxy.example")
    monkeypatch.setattr(auth.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(auth, "_exchange_code", fake_exchange)
    monkeypatch.setattr(auth, "save_credentials", saved.append)
    credentials = asyncio.run(auth.login_with_device_code())
    assert saved == [credentials]
    assert credentials["account_id"] == "acct-device"
    assert sleeps == [3, 3]
    assert requests[0] == (
        auth.DEVICE_CODE_URL,
        {"client_id": auth.CLIENT_ID},
        "http://proxy.example",
    )
    assert (
        requests[1:]
        == [
            (
                auth.DEVICE_TOKEN_URL,
                {"device_auth_id": "device-123", "user_code": "ABCD-EFGH"},
                "http://proxy.example",
            )
        ]
        * 3
    )
    output = capsys.readouterr().out
    assert auth.DEVICE_VERIFICATION_URL in output
    assert "ABCD-EFGH" in output


@pytest.mark.parametrize("status", [400, 404, 500])
def test_device_login_rejects_request_errors(monkeypatch, status) -> None:
    response = _FakeAiohttpResponse(status, {})
    monkeypatch.setattr(auth.aiohttp, "ClientSession", lambda: _FakeAiohttpSession(response))
    with pytest.raises(RuntimeError, match="not enabled|Device code request failed"):
        asyncio.run(auth.login_with_device_code())


def test_exchange_device_code_uses_device_redirect(monkeypatch) -> None:
    requests = []

    class RecordingSession(_FakeAiohttpSession):
        def post(self, url, data=None, proxy=None, json=None):
            requests.append(data)
            return self._response

    response = _FakeAiohttpResponse(200, {"access_token": "tok"})
    monkeypatch.setattr(auth.aiohttp, "ClientSession", lambda: RecordingSession(response))
    asyncio.run(auth._exchange_code("code", "verifier", auth.DEVICE_REDIRECT_URI))
    assert requests[0]["redirect_uri"] == auth.DEVICE_REDIRECT_URI


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"device_auth_id": "d"}, "missing user_code"),
        ({"user_code": "ABCD-EFGH"}, "missing device_auth_id"),
    ],
)
def test_device_login_rejects_missing_fields(monkeypatch, payload, message) -> None:
    response = _FakeAiohttpResponse(200, payload)
    monkeypatch.setattr(auth.aiohttp, "ClientSession", lambda: _FakeAiohttpSession(response))
    with pytest.raises(RuntimeError, match=message):
        asyncio.run(auth.login_with_device_code())


@pytest.mark.parametrize(("poll_status", "timeout"), [(400, 900), (403, 0)])
def test_device_login_stops_on_poll_error_or_timeout(monkeypatch, poll_status, timeout) -> None:
    responses = iter(
        [
            _FakeAiohttpResponse(200, {"device_auth_id": "d", "user_code": "ABCD-EFGH"}),
            _FakeAiohttpResponse(poll_status, {}),
        ]
    )

    class DeviceSession(_FakeAiohttpSession):
        def post(self, url, data=None, proxy=None, json=None):
            return next(responses)

    monkeypatch.setattr(auth.aiohttp, "ClientSession", lambda: DeviceSession(None))
    monkeypatch.setattr(auth, "_DEVICE_LOGIN_TIMEOUT", timeout)
    with pytest.raises(TimeoutError if timeout == 0 else RuntimeError):
        asyncio.run(auth.login_with_device_code())
