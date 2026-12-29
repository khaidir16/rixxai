"""Sliding-window rate limiter keyed by client address, held in memory."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable

from starlette.requests import Request

from app.config import RateRule

# Past this many tracked clients, idle entries are swept on the next check.
_SWEEP_THRESHOLD = 5_000


class RateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._hits: dict[tuple[str, str], deque[float]] = {}

    def check(self, bucket: str, client: str, rule: RateRule) -> float:
        """Record one request.

        Return 0 when the request is allowed, otherwise the number of seconds
        until the client may retry.
        """
        now = self._clock()
        key = (bucket, client)
        hits = self._hits.setdefault(key, deque())
        cutoff = now - rule.window_seconds
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if len(hits) >= rule.limit:
            return max(hits[0] + rule.window_seconds - now, 0.1)
        hits.append(now)
        if len(self._hits) > _SWEEP_THRESHOLD:
            self._sweep(now)
        return 0.0

    def _sweep(self, now: float) -> None:
        # Entries older than the longest window used by the app are safe to drop.
        horizon = now - 3_600.0
        stale = [key for key, hits in self._hits.items() if not hits or hits[-1] <= horizon]
        for key in stale:
            del self._hits[key]


def client_address(request: Request, trusted_proxy_hops: int) -> str:
    """Return the address of the client that reached the outermost trusted proxy.

    Each trusted proxy appends the peer that it saw to X-Forwarded-For, so the
    entry `trusted_proxy_hops` places from the right is the first one that the
    client could not forge.
    """
    peer = request.client.host if request.client else "unknown"
    if trusted_proxy_hops <= 0:
        return peer
    forwarded = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",")]
    forwarded = [part for part in forwarded if part]
    if len(forwarded) < trusted_proxy_hops:
        return peer
    return forwarded[-trusted_proxy_hops]
