"""Probe which request parameters the ChatGPT Codex Responses API actually accepts.

The proxy currently drops a whitelist of parameters (see
``codex_proxy.translator._requests._UNSUPPORTED_PARAMS``) without ever asking the
upstream whether it would accept them. This script asks: it sends a minimal
baseline request, then one variant per candidate parameter (in the *native*
Responses-API shape), and reports the HTTP status + error snippet for each.

Run it ON THE HOST that holds the OAuth credentials (``~/.codex-proxy``):

    uv run python scripts/probe_upstream_params.py
    uv run python scripts/probe_upstream_params.py --model gpt-5.6-sol

A 200 means upstream accepts the field; a 400 with a message naming the field
means it validates and rejects it (so we must translate, not pass it through).
"""

import argparse
import asyncio
import copy
from typing import Any

from curl_cffi.requests import AsyncSession

from codex_proxy.auth import ensure_credentials
from codex_proxy.config import RESPONSES_ENDPOINT
from codex_proxy.server._upstream import _build_upstream_headers

# A minimal, known-good Responses body — mirrors what the translator emits.
_BASELINE: dict[str, Any] = {
    "stream": True,
    "store": False,
    "instructions": "You are a helpful assistant.",
    "input": [{"role": "user", "content": [{"type": "input_text", "text": "Say hi."}]}],
    "include": ["reasoning.encrypted_content"],
}

# Each entry: (label, patch). The patch is merged onto a copy of the baseline.
# Native Responses-API field names — NOT the Chat Completions names — because
# that is the API the proxy actually talks to.
_CANDIDATES: list[tuple[str, dict[str, Any]]] = [
    ("temperature", {"temperature": 0.5}),
    ("top_p", {"top_p": 0.9}),
    ("frequency_penalty", {"frequency_penalty": 0.5}),
    ("presence_penalty", {"presence_penalty": 0.5}),
    ("max_output_tokens", {"max_output_tokens": 256}),
    ("text.format=json_object", {"text": {"format": {"type": "json_object"}}}),
    (
        "text.format=json_schema (structured outputs)",
        {
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "answer",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "properties": {"answer": {"type": "string"}},
                        "required": ["answer"],
                        "additionalProperties": False,
                    },
                }
            }
        },
    ),
    # Raw Chat-Completions field names, to confirm they are rejected as-is and so
    # must be translated rather than forwarded verbatim.
    ("response_format (raw CC name)", {"response_format": {"type": "json_object"}}),
    ("max_tokens (raw CC name)", {"max_tokens": 256}),
    ("stop", {"stop": ["\n\n"]}),
]

_ERROR_SNIPPET_LIMIT = 300


async def _probe(
    session: AsyncSession, headers: dict[str, str], model: str, label: str, patch: dict[str, Any]
) -> None:
    """Send baseline+patch once and print the upstream status and any error snippet."""
    body = copy.deepcopy(_BASELINE)
    body["model"] = model
    body.update(patch)
    try:
        resp = await session.post(
            RESPONSES_ENDPOINT, json=body, headers=headers, stream=True, timeout=60
        )
    except Exception as exc:
        print(f"  {label:<45} ERROR  {exc}")
        return

    status = resp.status_code
    snippet = ""
    if status != 200:
        chunks = [
            c.decode(errors="replace") if isinstance(c, bytes) else c
            async for c in resp.aiter_content()
        ]
        snippet = "".join(chunks).replace("\n", " ")[:_ERROR_SNIPPET_LIMIT]
    else:
        # Drain a little so the connection can be reused, then move on.
        async for _ in resp.aiter_content():
            break
    verdict = "OK  " if status == 200 else "REJECT"
    print(f"  {label:<45} {status} {verdict} {snippet}")


async def main() -> None:
    """Load credentials, probe each candidate parameter, and print a verdict table."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="gpt-5.6-sol", help="Model slug to probe with.")
    args = parser.parse_args()

    credentials = await ensure_credentials()
    headers = _build_upstream_headers(credentials, accept="text/event-stream")

    print(f"Endpoint: {RESPONSES_ENDPOINT}")
    print(f"Model:    {args.model}\n")
    print("Sending baseline + one variant per candidate parameter:\n")

    async with AsyncSession(impersonate="chrome", http_version="v1") as session:
        await _probe(session, headers, args.model, "(baseline, no extra params)", {})
        for label, patch in _CANDIDATES:
            await _probe(session, headers, args.model, label, patch)

    print("\nLegend: 200 OK = accepted; 4xx REJECT = upstream validates & rejects the field.")
    print("Fields shown by their Responses-API name; raw CC names probed to confirm rejection.")


if __name__ == "__main__":
    asyncio.run(main())
