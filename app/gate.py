"""First-in, first-out gate that caps simultaneous upstream requests."""

from __future__ import annotations

import asyncio
import contextlib
from collections import deque


class QueueFullError(RuntimeError):
    """Raised when the waiting line already holds the maximum number of tickets."""


class Ticket:
    """One request's place at the gate, either active or waiting."""

    def __init__(self) -> None:
        self._granted = asyncio.Event()

    @property
    def granted(self) -> bool:
        return self._granted.is_set()

    def grant(self) -> None:
        self._granted.set()

    async def wait(self, timeout: float) -> bool:
        """Wait up to `timeout` seconds and report whether the slot was granted."""
        try:
            await asyncio.wait_for(self._granted.wait(), timeout)
        except asyncio.TimeoutError:
            return False
        return True


class ConcurrencyGate:
    """Grant at most `limit` slots and queue up to `max_waiting` further tickets."""

    def __init__(self, limit: int, max_waiting: int) -> None:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        self._limit = limit
        self._max_waiting = max_waiting
        self._active = 0
        self._waiting: deque[Ticket] = deque()

    @property
    def active(self) -> int:
        return self._active

    @property
    def waiting(self) -> int:
        return len(self._waiting)

    def enter(self) -> Ticket:
        ticket = Ticket()
        if self._active < self._limit and not self._waiting:
            self._active += 1
            ticket.grant()
            return ticket
        if len(self._waiting) >= self._max_waiting:
            raise QueueFullError("antrean penuh")
        self._waiting.append(ticket)
        return ticket

    def position(self, ticket: Ticket) -> int:
        """Return the 1-based place of a waiting ticket, or 0 once it holds a slot."""
        if ticket.granted:
            return 0
        try:
            return self._waiting.index(ticket) + 1
        except ValueError:
            return 0

    def leave(self, ticket: Ticket) -> None:
        """Give the slot back, or drop a ticket that is still waiting."""
        if not ticket.granted:
            with contextlib.suppress(ValueError):
                self._waiting.remove(ticket)
            return
        self._active -= 1
        self._promote()

    def _promote(self) -> None:
        while self._waiting and self._active < self._limit:
            self._active += 1
            self._waiting.popleft().grant()
