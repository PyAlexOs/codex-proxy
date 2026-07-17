"""Tests for the async TTL cache helper."""

import asyncio

from codex_proxy import _cache
from codex_proxy._cache import AsyncTTLCache


def test_caches_value_and_reuses_within_ttl(monkeypatch) -> None:
    clock = {"t": 0.0}
    monkeypatch.setattr(_cache.time, "monotonic", lambda: clock["t"])
    calls = {"n": 0}

    async def loader() -> list[int]:
        calls["n"] += 1
        return [calls["n"]]

    cache: AsyncTTLCache[list[int]] = AsyncTTLCache(ttl=100, error_ttl=10, fallback=[-1])
    assert asyncio.run(cache.get(loader)) == [1]
    assert asyncio.run(cache.get(loader)) == [1]  # served from cache
    assert calls["n"] == 1


def test_refreshes_after_ttl_expires(monkeypatch) -> None:
    clock = {"t": 0.0}
    monkeypatch.setattr(_cache.time, "monotonic", lambda: clock["t"])
    calls = {"n": 0}

    async def loader() -> list[int]:
        calls["n"] += 1
        return [calls["n"]]

    cache: AsyncTTLCache[list[int]] = AsyncTTLCache(ttl=100, error_ttl=10, fallback=[-1])
    assert asyncio.run(cache.get(loader)) == [1]
    clock["t"] = 101
    assert asyncio.run(cache.get(loader)) == [2]
    assert calls["n"] == 2


def test_falls_back_and_uses_error_ttl(monkeypatch) -> None:
    clock = {"t": 0.0}
    monkeypatch.setattr(_cache.time, "monotonic", lambda: clock["t"])
    loads = {"n": 0}

    async def failing() -> list[str] | None:
        loads["n"] += 1
        return None

    cache: AsyncTTLCache[list[str]] = AsyncTTLCache(ttl=100, error_ttl=10, fallback=["fb"])
    assert asyncio.run(cache.get(failing)) == ["fb"]
    clock["t"] = 5  # within error_ttl -> cached fallback, no reload
    assert asyncio.run(cache.get(failing)) == ["fb"]
    assert loads["n"] == 1
    clock["t"] = 20  # past error_ttl -> retry
    assert asyncio.run(cache.get(failing)) == ["fb"]
    assert loads["n"] == 2


def test_clear_forces_reload() -> None:
    calls = {"n": 0}

    async def loader() -> list[int]:
        calls["n"] += 1
        return [calls["n"]]

    cache: AsyncTTLCache[list[int]] = AsyncTTLCache(ttl=100, error_ttl=10, fallback=[-1])
    assert asyncio.run(cache.get(loader)) == [1]
    cache.clear()
    assert asyncio.run(cache.get(loader)) == [2]
