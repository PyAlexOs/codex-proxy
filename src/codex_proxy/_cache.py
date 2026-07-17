"""A tiny async single-value cache with a TTL and stampede protection."""

import asyncio
import time
from collections.abc import Awaitable, Callable


class AsyncTTLCache[T]:
    """Memoize one async-produced value with time-based expiry.

    The loader returns a fresh value, or None to signal failure. Successful
    values are cached for `ttl`; failures serve `fallback` for the shorter
    `error_ttl`, so a transient outage recovers soon without hammering the
    source. A lock collapses concurrent misses into a single load.
    """

    def __init__(self, *, ttl: float, error_ttl: float, fallback: T) -> None:
        self._ttl = ttl
        self._error_ttl = error_ttl
        self._fallback = fallback
        self._value: T | None = None
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def get(self, loader: Callable[[], Awaitable[T | None]]) -> T:
        """Return the cached value, refreshing via `loader` once it has expired.

        Args:
            loader: Coroutine returning the fresh value, or None on failure.

        Returns:
            The fresh value, the still-valid cached value, or the fallback.
        """
        if self._value is not None and time.monotonic() < self._expires_at:
            return self._value

        async with self._lock:
            # Another waiter may have refreshed the value while we held back.
            if self._value is not None and time.monotonic() < self._expires_at:
                return self._value

            fresh = await loader()
            if fresh is not None:
                self._value = fresh
                self._expires_at = time.monotonic() + self._ttl
                return fresh

            self._value = self._fallback
            self._expires_at = time.monotonic() + self._error_ttl
            return self._fallback

    def clear(self) -> None:
        """Drop the cached value so the next `get` reloads."""
        self._value = None
        self._expires_at = 0.0
