"""Probe whether the Codex Responses API *enforces* a strict json_schema (constrained decoding).

The parameter probe (``probe_upstream_params.py``) only proves upstream *accepts*
``text.format`` with a json_schema (HTTP 200). It does NOT prove upstream
constrains decoding to that schema. This script proves the stronger property:
it sends a deliberately non-typical strict schema — an OBJECT keyed by technique
ID (mirroring services.report._mitre.MitreAnnotations), plus a prompt that tempts
a "human" list — then reads the streamed output and reports whether the model
returned the schema-exact object or fell back to a free-form list.

Run it ON THE HOST that holds the OAuth credentials (``~/.codex-proxy``):

    uv run python scripts/probe_structured_output.py
    uv run python scripts/probe_structured_output.py --model gpt-5.6-sol

Verdict:
  ENFORCED  -> output is a JSON object keyed exactly by the schema's fields.
  NOT ENFORCED -> output is a list / wrong shape (schema was ignored on decode).
"""

import argparse
import asyncio
import json
from typing import Any

from curl_cffi.requests import AsyncSession

from codex_proxy.auth import ensure_credentials
from codex_proxy.config import RESPONSES_ENDPOINT
from codex_proxy.server._upstream import _build_upstream_headers

# A strict, object-keyed-by-ID schema — the shape that only survives when the
# provider constrains decoding. Each field is one technique annotation.
_TECHNIQUE_IDS = ["T1059_001", "T1204_002", "T1071_001"]

_ANNOTATION = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["present", "absent", "unclear"]},
        "reasoning": {"type": "string"},
    },
    "required": ["status", "reasoning"],
    "additionalProperties": False,
}

_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {tid: _ANNOTATION for tid in _TECHNIQUE_IDS},
    "required": list(_TECHNIQUE_IDS),
    "additionalProperties": False,
}

# A prompt that nudges toward a free-form list, so a non-enforcing provider
# visibly falls back instead of accidentally matching the object shape.
_PROMPT = (
    "For each MITRE ATT&CK technique, say whether it is present in a phishing "
    "attack and why. Techniques: T1059.001, T1204.002, T1071.001."
)


def _build_body(model: str) -> dict[str, Any]:
    return {
        "model": model,
        "stream": True,
        "store": False,
        "instructions": "You are a MITRE ATT&CK annotator. Respond in json.",
        "input": [{"role": "user", "content": [{"type": "input_text", "text": _PROMPT}]}],
        "include": ["reasoning.encrypted_content"],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "MitreAnnotations",
                "strict": True,
                "schema": _SCHEMA,
            }
        },
    }


async def _collect_output_text(resp: Any) -> str:
    """Accumulate response.output_text.delta payloads from the upstream SSE stream."""
    buffer = ""
    parts: list[str] = []
    async for chunk in resp.aiter_content():
        buffer += chunk.decode(errors="replace") if isinstance(chunk, bytes) else chunk
        while "\n" in buffer:
            line, buffer = buffer.split("\n", 1)
            stripped = line.strip()
            if not stripped.startswith("data: "):
                continue
            payload = stripped[6:]
            if payload == "[DONE]":
                continue
            try:
                event = json.loads(payload)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "response.output_text.delta":
                delta = event.get("delta")
                if isinstance(delta, str):
                    parts.append(delta)
    return "".join(parts)


def _verdict(text: str) -> str:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return "NOT ENFORCED (output is not valid JSON)"
    if isinstance(parsed, list):
        return "NOT ENFORCED (output is a list, not the schema object)"
    if not isinstance(parsed, dict):
        return f"NOT ENFORCED (top-level is {type(parsed).__name__}, not object)"
    keys = set(parsed.keys())
    if keys == set(_TECHNIQUE_IDS):
        return "ENFORCED (object keyed exactly by the schema fields)"
    return f"PARTIAL (object, but keys={sorted(keys)} != schema fields)"


async def main() -> None:
    """Send one strict-schema request and report whether the output honors the schema."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="gpt-5.6-sol", help="Model slug to probe with.")
    args = parser.parse_args()

    credentials = await ensure_credentials()
    headers = _build_upstream_headers(credentials, accept="text/event-stream")

    print(f"Endpoint: {RESPONSES_ENDPOINT}")
    print(f"Model:    {args.model}")
    print(f"Schema:   object with required fields {_TECHNIQUE_IDS}\n")

    async with AsyncSession(impersonate="chrome", http_version="v1") as session:
        resp = await session.post(
            RESPONSES_ENDPOINT,
            json=_build_body(args.model),
            headers=headers,
            stream=True,
            timeout=120,
        )
        if resp.status_code != 200:
            body = "".join(
                c.decode(errors="replace") if isinstance(c, bytes) else c
                async for c in resp.aiter_content()
            )
            print(f"Request rejected: {resp.status_code}\n{body[:500]}")
            return
        output = await _collect_output_text(resp)

    print("--- model output ---")
    print(output or "(empty)")
    print("--- verdict ---")
    print(_verdict(output))


if __name__ == "__main__":
    asyncio.run(main())
