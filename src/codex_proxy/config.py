"""Constants for the OpenAI Codex OAuth flow and API endpoints."""

from pathlib import Path
from typing import Any, Final

# OAuth constants (from pi-mono / OpenAI Codex CLI)
CLIENT_ID: Final = "app_EMoamEEZ73f0CkXaXp7hrann"
AUTHORIZE_URL: Final = "https://auth.openai.com/oauth/authorize"
TOKEN_URL: Final = "https://auth.openai.com/oauth/token"
DEVICE_CODE_URL: Final = "https://auth.openai.com/api/accounts/deviceauth/usercode"
DEVICE_TOKEN_URL: Final = "https://auth.openai.com/api/accounts/deviceauth/token"
DEVICE_VERIFICATION_URL: Final = "https://auth.openai.com/codex/device"
DEVICE_REDIRECT_URI: Final = "https://auth.openai.com/deviceauth/callback"
CALLBACK_PORT: Final = 1455
REDIRECT_URI: Final = "http://localhost:1455/auth/callback"
SCOPE: Final = "openid profile email offline_access"

JWT_CLAIM_PATH: Final = "https://api.openai.com/auth"

CHATGPT_BACKEND_URL: Final = "https://chatgpt.com/backend-api"
RESPONSES_ENDPOINT: Final = f"{CHATGPT_BACKEND_URL}/codex/responses"
USAGE_ENDPOINT: Final = f"{CHATGPT_BACKEND_URL}/wham/usage"
MODELS_ENDPOINT: Final = f"{CHATGPT_BACKEND_URL}/codex/models"

# The codex models endpoint gates its list by client_version: low versions get
# the full set, some mid versions return an empty list. "0.0.0" reliably returns
# everything; empty/error responses fall back to CODEX_MODELS below.
CODEX_MODELS_CLIENT_VERSION: Final = "0.0.0"

CONFIG_DIR: Final = Path.home() / ".codex-proxy"
CREDENTIALS_FILE: Final = CONFIG_DIR / "credentials.json"
ACCOUNTS_DIR: Final = CONFIG_DIR / "accounts"
REGISTRY_FILE: Final = ACCOUNTS_DIR / "registry.json"

DEFAULT_PORT: Final = 8787
DEFAULT_HOST: Final = "0.0.0.0"

# Static fallback model list, used when the live codex models endpoint is
# unreachable or the proxy is not logged in. Snapshot of the live list; the
# running proxy refreshes it from MODELS_ENDPOINT (see server/_handlers.py).
CODEX_MODELS: Final[list[dict[str, Any]]] = [
    {"id": "gpt-5.6-sol", "object": "model", "owned_by": "openai"},
    {"id": "gpt-5.6-terra", "object": "model", "owned_by": "openai"},
    {"id": "gpt-5.6-luna", "object": "model", "owned_by": "openai"},
    {"id": "gpt-5.5", "object": "model", "owned_by": "openai"},
    {"id": "gpt-5.4", "object": "model", "owned_by": "openai"},
    {"id": "gpt-5.4-mini", "object": "model", "owned_by": "openai"},
    {"id": "codex-auto-review", "object": "model", "owned_by": "openai"},
]
