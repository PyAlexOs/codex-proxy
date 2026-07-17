"""aiohttp application factory, upstream session lifecycle, and server entrypoint."""

import logging
import os

from aiohttp import web
from curl_cffi import CurlOpt
from curl_cffi.requests import AsyncSession

from codex_proxy.server._handlers import (
    handle_chat_completions,
    handle_count_tokens,
    handle_health,
    handle_messages,
    handle_models,
    handle_responses,
)
from codex_proxy.server._middleware import _API_KEY, api_key_middleware

log = logging.getLogger(__name__)


async def _create_upstream_session(app: web.Application) -> None:
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    app["upstream_session"] = AsyncSession(
        impersonate="chrome",
        proxies={"https": proxy} if proxy else None,
        http_version="v1",
        curl_options={CurlOpt.TCP_KEEPALIVE: 1},
    )


async def _close_upstream_session(app: web.Application) -> None:
    session: AsyncSession = app["upstream_session"]
    await session.close()


def create_app() -> web.Application:
    """Create the aiohttp application."""
    middlewares = [api_key_middleware] if _API_KEY else []
    if _API_KEY:
        log.info("API key authentication enabled")
    else:
        log.warning("No CODEX_PROXY_API_KEY set — running without authentication")
    app = web.Application(middlewares=middlewares)
    app.on_startup.append(_create_upstream_session)
    app.on_cleanup.append(_close_upstream_session)
    app.router.add_get("/health", handle_health)
    app.router.add_get("/v1/models", handle_models)
    app.router.add_get("/models", handle_models)
    app.router.add_post("/v1/chat/completions", handle_chat_completions)
    app.router.add_post("/chat/completions", handle_chat_completions)
    app.router.add_post("/v1/responses", handle_responses)
    app.router.add_post("/responses", handle_responses)
    app.router.add_post("/v1/messages", handle_messages)
    app.router.add_post("/messages", handle_messages)
    app.router.add_post("/v1/messages/count_tokens", handle_count_tokens)
    app.router.add_post("/messages/count_tokens", handle_count_tokens)
    return app


def run_server(host: str, port: int) -> None:
    """Start the proxy server."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    app = create_app()
    log.info("Starting codex-proxy on %s:%d", host, port)
    log.info(
        "Endpoints: POST /v1/chat/completions, POST /v1/responses, POST /v1/messages, GET /v1/models, GET /health"
    )
    web.run_app(app, host=host, port=port, print=None)
