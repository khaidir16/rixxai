"""Sliding-window rate limiter keyed by client address, held in memory."""

from __future__ import annotations

import ipaddress
import time
from collections import deque
from collections.abc import Callable

from starlette.requests import Request

from app.config import RateRule

# Past this many tracked clients, idle entries are swept, at most once per interval.
_SWEEP_THRESHOLD = 5_000
_SWEEP_INTERVAL_SECONDS = 30.0
# No rule of the app uses a window longer than this, so older entries carry no weight.
_IDLE_SECONDS = 900.0
# Hard ceiling on tracked clients. Past it the limiter forgets the least recent half.
_MAX_CLIENTS = 50_000


class RateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._swept_at = float("-inf")

    def check(self, bucket: str, client: str, rule: RateRule) -> float:
        """Record one request.

        Return 0 when the request is allowed, otherwise the number of seconds
        until the client may retry.
        """
        now = self._clock()
        key = (bucket, client_key(client))
        hits = self._hits.setdefault(key, deque())
        cutoff = now - rule.window_seconds
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if len(hits) >= rule.limit:
            return max(hits[0] + rule.window_seconds - now, 0.1)
        hits.append(now)
        if len(self._hits) > _SWEEP_THRESHOLD and now - self._swept_at >= _SWEEP_INTERVAL_SECONDS:
            self._sweep(now)
        return 0.0

    @property
    def tracked(self) -> int:
        return len(self._hits)

    def _sweep(self, now: float) -> None:
        self._swept_at = now
        horizon = now - _IDLE_SECONDS
        stale = [key for key, hits in self._hits.items() if not hits or hits[-1] <= horizon]
        for key in stale:
            del self._hits[key]
        if len(self._hits) > _MAX_CLIENTS:
            by_recency = sorted(self._hits, key=lambda key: self._hits[key][-1])
            for key in by_recency[: len(by_recency) // 2]:
                del self._hits[key]


def client_key(client: str) -> str:
    """Group IPv6 addresses by /64, since one subscriber controls a whole /64."""
    try:
        address = ipaddress.ip_address(client)
    except ValueError:
        return client
    if address.version == 6:
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network((int(address) >> 64 << 64, 64)).network_address)
    return client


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
