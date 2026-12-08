# codex-proxy

Local proxy that exposes ChatGPT Codex models as an OpenAI-compatible API, using your ChatGPT Plus/Pro subscription quota.

It also exposes a minimal Anthropic Messages API shim so Claude Code can use the same local proxy and still spend your ChatGPT Codex quota.

```
Client (curl, CLINE, aider, ...) ──POST /v1/chat/completions──▶ codex-proxy ──▶ chatgpt.com/backend-api/codex/responses
              ◀── OpenAI SSE ──────────────────────────────────────────────────◀── Responses API SSE

Claude Code ──POST /v1/messages──▶ codex-proxy ──▶ chatgpt.com/backend-api/codex/responses
            ◀── Anthropic SSE ────────────────────────────────────────────────◀── Responses API SSE
```

## Quick Start

```bash
# Install (uv creates the venv and installs the dev group)
uv sync

# Login (opens browser for ChatGPT OAuth)
uv run codex-proxy login

# Login from a headless machine (prints a link and one-time code)
uv run codex-proxy login --with-device-code

# Start proxy
uv run codex-proxy serve                # default: 0.0.0.0:8787
uv run codex-proxy serve -p 9000        # custom port

# List saved accounts with usage
uv run codex-proxy accounts

# Switch active account by account id and show its usage
uv run codex-proxy switch <account-id>

# Remove one saved account by account id
uv run codex-proxy accounts --remove <account-id>
```

> Requires Python 3.12+ and [`uv`](https://docs.astral.sh/uv/). After `uv sync`, the `codex-proxy` entrypoint is available via `uv run codex-proxy ...` (or directly on `PATH` inside an activated `.venv`).

## Docker

Deploy files live in `deploy/`.

```bash
# 1. Log in ON THE HOST first — OAuth needs a browser + localhost callback.
uv run codex-proxy login

# 2. Build and start the container (mounts ~/.codex-proxy for the tokens).
docker compose -f deploy/docker-compose.yml up --build
```

The proxy then listens on `http://localhost:8787`; point clients at it as usual.

Plain `docker` without compose:

```bash
docker build -f deploy/Dockerfile -t codex-proxy .
docker run --rm -p 8787:8787 -v ~/.codex-proxy:/home/appuser/.codex-proxy codex-proxy
```

Notes:

- **Login options.** Browser login runs on the host and needs the `localhost:1455` callback. For headless login, use `codex-proxy login --with-device-code` and open the printed link on another device. The container reuses the host's `~/.codex-proxy` tokens (mounted read-write, so auto-refresh persists).
- **File ownership.** The container runs as uid 1000; `~/.codex-proxy` must be writable by it (true when your host user is uid 1000, the common default). Override the source with `CODEX_PROXY_HOME=/path`.
- **Env knobs:** `PORT` (host port, default 8787), `CODEX_PROXY_API_KEY` (require client auth), `HTTPS_PROXY` (upstream proxy).

## Authentication

### Downstream (clients → proxy)

When the `CODEX_PROXY_API_KEY` environment variable is set, all requests (except `/health`) must include a valid API key:

```
Authorization: Bearer <key>
# or
X-API-Key: <key>
```

If `CODEX_PROXY_API_KEY` is not set, the proxy runs without authentication (suitable for localhost-only use).

The systemd unit sets this to `codex-proxy` by default.

### Upstream (proxy → ChatGPT)

Upstream authentication is handled automatically via ChatGPT OAuth tokens stored in `~/.codex-proxy/credentials.json`. When you save multiple logins, snapshots are also kept under `~/.codex-proxy/accounts/`, and `codex-proxy switch <label|email|account_id>` updates the active `credentials.json`.

Run `codex-proxy login` to add the current account, `codex-proxy accounts` to list all saved accounts with usage and account ids, `codex-proxy switch <account-id>` to change the active account, and `codex-proxy accounts --remove <account-id>` to delete one saved account.

For login without a local browser or callback port, run `uv run codex-proxy login --with-device-code`. Open the printed link, sign in, and enter the one-time code. The command waits up to 15 minutes, then saves and activates the account after approval. Device code login must be enabled in ChatGPT settings.

## Network Access

The proxy listens on `0.0.0.0:8787` by default, making it accessible from:

| Source | Address | Notes |
|--------|---------|-------|
| Localhost | `http://localhost:8787` | HaL subagents, local tools |
| Tailscale | `http://100.x.x.x:8787` | Remote machines on the same tailnet |

> **Security**: API key authentication + Tailscale ACLs + host firewall. The proxy does not need to be exposed to the public internet.

## Proxy Support

If you're in a region that requires a proxy to access OpenAI services, set `HTTPS_PROXY` before running commands:

```bash
export HTTPS_PROXY=http://127.0.0.1:7890

codex-proxy login    # proxy used for token exchange
codex-proxy serve    # proxy used for upstream API calls
```

## Usage

Once the proxy is running, point any OpenAI-compatible client at it:

```bash
curl http://localhost:8787/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer codex-proxy" \
  -d '{"model":"gpt-5.1","messages":[{"role":"user","content":"Hello!"}],"stream":true}'
```

### Available Models

`GET /v1/models` returns the live list fetched from the ChatGPT backend (cached
for 6 hours). If the proxy is not logged in or the backend is unreachable, it
falls back to the static snapshot in `codex_proxy/config.py` (`CODEX_MODELS`):

- `gpt-5.6-sol`
- `gpt-5.6-terra`
- `gpt-5.6-luna`
- `gpt-5.5`
- `gpt-5.4`
- `gpt-5.4-mini`
- `codex-auto-review`

The list is display-only, not a whitelist — you can request any model id and it
is forwarded upstream (after name normalization).

### Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | `/v1/chat/completions` | Chat completions (streaming and non-streaming) |
| POST | `/v1/responses` | Responses API (streaming/non-streaming) |
| POST | `/v1/messages` | Anthropic Messages API shim for Claude Code |
| POST | `/v1/messages/count_tokens` | Approximate Anthropic input token counting |
| GET | `/v1/models` | List available models |
| GET | `/health` | Health check (no auth required) |

## Integration Guide

codex-proxy exposes a standard OpenAI-compatible API at `http://localhost:8787/v1`. Any tool that supports a custom OpenAI base URL can use it directly.

### LiteLLM (used by HaL and many other tools)

```python
import litellm

response = litellm.completion(
    model="openai/gpt-5.1",
    messages=[{"role": "user", "content": "Hello!"}],
    api_base="http://localhost:8787",
    api_key="codex-proxy",
    stream=True,
)
for chunk in response:
    print(chunk.choices[0].delta.content or "", end="")
```

If LiteLLM routes Codex-family calls to the Responses API, this proxy also supports:

```python
response = litellm.responses(
    model="openai/gpt-5.1-codex",
    input="Hello!",
    api_base="http://localhost:8787",
    api_key="codex-proxy",
    stream=True,
)
```

`/v1/responses` includes LiteLLM compatibility normalization for common payload variants such as `max_output_tokens`, chat-style `tools`/`tool_choice`, and OpenAI-style `input` message items.

### Any OpenAI-compatible CLI Agent

Most CLI agents (e.g., aider, bub, goose) support custom base URLs. For remote access via Tailscale:

```bash
export OPENAI_API_BASE=http://<tailscale-ip>:8787/v1
export OPENAI_API_KEY=codex-proxy
export OPENAI_MODEL=gpt-5.1
```

Adjust the environment variable names to match your tool's conventions.

### Claude Code

Point Claude Code at the local proxy:

```bash
export ANTHROPIC_BASE_URL=http://localhost:8787
export ANTHROPIC_API_KEY=codex-proxy

claude
```

The Anthropic-compatible layer maps Claude-style `/v1/messages` requests onto the same ChatGPT Codex backend used by the OpenAI-compatible endpoints. Claude model names are translated onto available Codex models automatically.

Current model mapping is intentionally simple:

- `claude-opus*` → `gpt-5.4`
- `claude-sonnet*` → `gpt-5.3-codex`
- `claude-haiku*` → `gpt-5.4-mini`

Thinking requests are forwarded as Codex reasoning effort where possible. Streaming text and tool events are supported, but Anthropic-style visible thinking blocks are not yet re-emitted as separate Claude thinking events.

### General Pattern

| Setting | Value |
|---------|-------|
| Base URL | `http://localhost:8787/v1` (or `http://<tailscale-ip>:8787/v1`) |
| API Key | Value of `CODEX_PROXY_API_KEY` (default: `codex-proxy`) |
| Model | `gpt-5.1` (or any model from the list above) |

## How It Works

1. **OAuth PKCE** — `codex-proxy login` runs a standard OAuth 2.0 + PKCE flow against `auth.openai.com`, storing tokens in `~/.codex-proxy/credentials.json`
2. **Token auto-refresh** — expired tokens are automatically refreshed using the stored refresh token
3. **TLS fingerprint** — uses `curl_cffi` with Chrome impersonation to bypass Cloudflare bot detection
4. **Request translation** — OpenAI Chat Completions format is converted to ChatGPT Responses API format
5. **Response translation** — Responses API SSE events are translated back to OpenAI Chat Completions SSE chunks (including tool calls and usage)
6. **API key middleware** — optional downstream authentication via `CODEX_PROXY_API_KEY` environment variable

## Disclaimer

This project uses the unofficial ChatGPT backend API (`chatgpt.com/backend-api`). It is not endorsed by OpenAI and may break at any time. Use at your own risk.
