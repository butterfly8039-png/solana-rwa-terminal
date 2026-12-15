"""Shared async HTTP helpers: one pooled client, a tiny TTL cache, safe JSON fetches."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable

import httpx

from .config import get_settings

log = logging.getLogger("rwa_terminal.http")

USER_AGENT = "rdx-solana-rwa-terminal/1.0 (+https://github.com/rdx-solana-rwa-terminal)"

_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    """Return a process-wide AsyncClient (re-created if closed)."""
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(get_settings().http_timeout_seconds),
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            follow_redirects=True,
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        )
    return _client


async def close_client() -> None:
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None


class UpstreamError(Exception):
    """Raised when an upstream API is unreachable or answers with an error."""

    def __init__(self, source: str, message: str, status: int | None = None):
        super().__init__(f"{source}: {message}")
        self.source = source
        self.status = status
        self.message = message


async def get_json(url: str, *, params: dict | None = None, headers: dict | None = None, source: str = "upstream") -> Any:
    try:
        resp = await get_client().get(url, params=params, headers=headers)
    except httpx.HTTPError as exc:
        raise UpstreamError(source, f"network error: {exc.__class__.__name__}") from exc
    if resp.status_code >= 400:
        raise UpstreamError(source, f"HTTP {resp.status_code}: {resp.text[:200]}", resp.status_code)
    try:
        return resp.json()
    except ValueError as exc:
        raise UpstreamError(source, "invalid JSON response") from exc


async def post_json(url: str, payload: Any, *, headers: dict | None = None, source: str = "upstream") -> Any:
    try:
        resp = await get_client().post(url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise UpstreamError(source, f"network error: {exc.__class__.__name__}") from exc
    if resp.status_code >= 400:
        raise UpstreamError(source, f"HTTP {resp.status_code}: {resp.text[:200]}", resp.status_code)
    try:
        return resp.json()
    except ValueError as exc:
        raise UpstreamError(source, "invalid JSON response") from exc


class TTLCache:
    """Async-safe memo cache keyed by string, with per-key locks to avoid stampedes."""

    max_stale_seconds = 600.0

    def __init__(self) -> None:
        self._data: dict[str, tuple[float, Any]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._tasks: set[asyncio.Task] = set()

    async def get_or_set(
        self, key: str, ttl: float, factory: Callable[[], Awaitable[Any]], swr: bool = False
    ) -> Any:
        """Return a cached value, computing it at most once at a time per key.

        With ``swr`` (stale-while-revalidate), an expired value that is less than
        ``max_stale_seconds`` old is returned immediately and refreshed in the
        background, so slow analytics never show an empty screen after the first load.
        """
        now = time.monotonic()
        hit = self._data.get(key)
        if hit and hit[0] > now:
            return hit[1]
        lock = self._locks.setdefault(key, asyncio.Lock())
        if swr and hit and now - hit[0] < self.max_stale_seconds:
            if not lock.locked():
                task = asyncio.create_task(self._refresh(key, ttl, factory, lock))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
            return hit[1]
        async with lock:
            hit = self._data.get(key)
            if hit and hit[0] > time.monotonic():
                return hit[1]
            try:
                value = await factory()
            except UpstreamError:
                # Serve the last good value (e.g. during a 429 burst) if it is not too old.
                if hit and time.monotonic() - hit[0] < self.max_stale_seconds:
                    log.warning("serving stale cache for %s", key)
                    return hit[1]
                raise
            self._data[key] = (time.monotonic() + ttl, value)
            return value

    async def _refresh(self, key: str, ttl: float, factory: Callable[[], Awaitable[Any]], lock: asyncio.Lock) -> None:
        async with lock:
            try:
                value = await factory()
            except Exception as exc:  # keep serving the stale value
                log.warning("background refresh of %s failed: %s", key, exc)
                return
            self._data[key] = (time.monotonic() + ttl, value)

    def clear(self) -> None:
        self._data.clear()


cache = TTLCache()


def to_float(value: Any) -> float | None:
    """Convert API numerics (often strings) to float; None on anything unusable."""
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return f
