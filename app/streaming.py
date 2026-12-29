"""Streaming response that cannot hold an upstream slot hostage."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import TypeVar

from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

logger = logging.getLogger(__name__)

T = TypeVar("T")


async def with_heartbeat(
    source: AsyncGenerator[T, None], interval_seconds: float
) -> AsyncGenerator[T | None, None]:
    """Yield the items of `source`, and None whenever it stays silent for the interval.

    One task owns `source` from start to end, so a heartbeat never cancels a
    read that is in progress. Closing this generator closes `source`.
    """
    queue: asyncio.Queue[T] = asyncio.Queue(maxsize=64)

    async def pump() -> None:
        async with aclosing(source) as items:
            async for item in items:
                await queue.put(item)

    task = asyncio.create_task(pump())
    try:
        while not (task.done() and queue.empty()):
            getter = asyncio.ensure_future(queue.get())
            try:
                await asyncio.wait(
                    {getter, task}, timeout=interval_seconds, return_when=asyncio.FIRST_COMPLETED
                )
                if getter.done():
                    yield getter.result()
                elif not task.done():
                    yield None
            finally:
                getter.cancel()
        # Raise the error that ended the source, if there was one.
        task.result()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


class GuardedStream(StreamingResponse):
    """Server-sent event stream with two guarantees.

    The generator is closed as soon as the response ends for any reason, so its
    `finally` block gives the upstream slot back at once. A client that stops
    reading, or that reads longer than the deadline allows, is dropped.
    """

    def __init__(
        self,
        events: AsyncGenerator[bytes, None],
        send_timeout_seconds: float,
        deadline_seconds: float,
    ) -> None:
        super().__init__(
            events,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        )
        self._events = events
        self._send_timeout = send_timeout_seconds
        self._deadline = deadline_seconds

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self._events.aclose()

    async def stream_response(self, send: Send) -> None:
        await send({"type": "http.response.start", "status": self.status_code, "headers": self.raw_headers})
        started = time.monotonic()
        async for chunk in self._events:
            message = {"type": "http.response.body", "body": chunk, "more_body": True}
            try:
                await asyncio.wait_for(send(message), self._send_timeout)
            except asyncio.TimeoutError:
                logger.warning("Aliran dihentikan karena klien berhenti membaca")
                return
            if time.monotonic() - started > self._deadline:
                logger.warning("Aliran dihentikan karena melewati batas waktu")
                return
        await send({"type": "http.response.body", "body": b"", "more_body": False})
