"""Tests for the app factory and upstream session lifecycle."""

import asyncio

from codex_proxy.server import _app


def test_create_app_registers_core_routes() -> None:
    app = _app.create_app()
    paths = {
        route.resource.get_info().get("path")
        for route in app.router.routes()
        if route.resource is not None
    }
    assert "/health" in paths
    assert "/v1/chat/completions" in paths
    assert "/v1/messages" in paths


def test_create_app_without_api_key_has_no_middleware(monkeypatch) -> None:
    monkeypatch.setattr(_app, "_API_KEY", None)
    app = _app.create_app()
    assert len(app.middlewares) == 0


def test_create_app_with_api_key_adds_middleware(monkeypatch) -> None:
    monkeypatch.setattr(_app, "_API_KEY", "secret")
    app = _app.create_app()
    assert len(app.middlewares) == 1


def test_upstream_session_lifecycle(monkeypatch) -> None:
    class _FakeSession:
        def __init__(self, **kwargs) -> None:
            self.closed = False

        async def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(_app, "AsyncSession", _FakeSession)
    app: dict = {}
    asyncio.run(_app._create_upstream_session(app))
    assert isinstance(app["upstream_session"], _FakeSession)

    asyncio.run(_app._close_upstream_session(app))
    assert app["upstream_session"].closed is True
