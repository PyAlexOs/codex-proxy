"""Optional API-key authentication middleware for downstream clients."""

import logging
import os

from aiohttp import web
from aiohttp.typedefs import Handler

log = logging.getLogger(__name__)

# --- API key authentication middleware ---
_API_KEY = os.environ.get("CODEX_PROXY_API_KEY")
_PUBLIC_PATHS = {"/health"}


@web.middleware
async def api_key_middleware(request: web.Request, handler: Handler) -> web.StreamResponse:
    """Reject requests without a valid API key (if CODEX_PROXY_API_KEY is set)."""
    if not _API_KEY or request.path in _PUBLIC_PATHS:
        return await handler(request)

    auth = request.headers.get("Authorization", "")
    api_key_header = request.headers.get("X-API-Key", "")

    provided = None
    if auth.startswith("Bearer "):
        provided = auth[7:]
    elif api_key_header:
        provided = api_key_header

    if provided != _API_KEY:
        return web.json_response(
            {"error": {"message": "Invalid or missing API key", "type": "auth_error"}},
            status=401,
        )
    return await handler(request)
