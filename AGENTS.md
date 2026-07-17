# Repository Guidelines

## Project Structure & Module Organization
`src/codex_proxy/` holds the runtime code (src-layout). Keep CLI entrypoints in `src/codex_proxy/cli.py`, HTTP server logic in `src/codex_proxy/server.py`, request/response mapping in `src/codex_proxy/translator.py`, and account or auth state in `src/codex_proxy/accounts.py`, `src/codex_proxy/auth.py`, and `src/codex_proxy/config.py`. Put unit tests in `tests/unit/` with names like `test_server.py` and `test_auth.py`. `README.md` is the user-facing setup guide; update it when commands or behavior change.

## Build, Test, and Development Commands
Use Python 3.12+ and `uv` for environment and dependency management.

```bash
uv sync
```
Creates/updates the local `.venv` and installs the package (editable) with the `dev` dependency group (test, lint, and type tools). `uv.lock` pins the resolved versions; run `uv sync --frozen` in CI to install exactly the lock.

```bash
uv run codex-proxy login
uv run codex-proxy serve -p 9000
```
Logs into ChatGPT and starts the local proxy for manual checks.

```bash
uv run --frozen pytest
uv run --frozen pytest tests/unit/test_server.py
uv run --frozen ruff check .
uv run --frozen ruff format --check .
uv run --frozen mypy src
```
Run the full suite, a focused test file, the linter, the formatter check, and the type checker before opening a PR. "Done" (DoD) means `ruff format --check`, `ruff check`, `mypy`, and `pytest` are all green — never commit red tests.

## Coding Style & Naming Conventions
Follow the existing Python style: 4-space indentation, type hints on new or changed functions, and short module docstrings where helpful. Use `snake_case` for files, functions, and variables; keep CLI command names short and action-based, such as `login`, `serve`, and `switch`. Ruff is the formatting gate here, with a 100-character line target, and `mypy` runs in strict mode over `src`.

- Extract magic literals (truncation limits, id/token lengths) into named module-level constants annotated with `typing.Final` — name them by meaning, not value, and prefix private ones with `_`.
- Build JSON with `json.dumps` rather than concatenating strings; reach for the stdlib serializer instead of hand-assembling payloads.

## Testing Guidelines
Tests use `pytest` and `pytest-asyncio`. Add or update tests whenever you touch routing, auth, account switching, usage lookup, or translation logic. Prefer small, direct test cases that match the current pattern: one behavior per test, realistic request payloads, and explicit assertions on normalized output. Name new files `test_<area>.py` and new tests `test_<expected_behavior>()`.

## Commit & Pull Request Guidelines
The contributor stages and commits their own work; an assistant only edits files unless explicitly asked to commit, and **never** adds `Co-Authored-By` trailers or any AI attribution to commits. Recent history mixes plain imperative subjects (`Fix login callback port handling`) with lightweight prefixes (`feat:`, `fix:`). Keep commit titles short, imperative, and specific to one change. PRs should explain what changed, how you verified it (`pytest`, `ruff check .`, manual `codex-proxy serve` smoke test), and call out any user-visible API or auth changes. Include example requests or screenshots only when behavior at the CLI or HTTP layer changed.

## Security & Configuration Tips
Never commit real tokens, account snapshots, or anything from `~/.codex-proxy/`. When testing auth or usage flows, prefer local environment variables such as `CODEX_PROXY_API_KEY` and `HTTPS_PROXY` instead of hardcoding secrets.
