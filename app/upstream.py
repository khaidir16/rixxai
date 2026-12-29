"""Client for the ComputeHub Ollama gateway."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import struct
import time
from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)

# The gateway answers 429 while its two slots are taken, which also happens when
# another copy of this app or another program uses the same key. The delay grows
# from 1.5 to 5 seconds, so twenty attempts wait about a minute and a half.
_BUSY_RETRIES = 20
_BUSY_DELAY_SECONDS = 1.5
_BUSY_MAX_DELAY_SECONDS = 5.0
_MODELS_TTL_SECONDS = 300.0


class UpstreamError(Exception):
    """A gateway failure, carrying a message that is safe to show to users."""

    def __init__(self, public_message: str, status: int = 502) -> None:
        super().__init__(public_message)
        self.public_message = public_message
        self.status = status


@dataclass(frozen=True)
class ChatEvent:
    # "busy" reports that the gateway is full and the request will be sent again.
    kind: Literal["content", "reasoning", "usage", "busy"]
    text: str = ""
    usage: dict[str, int] = field(default_factory=dict)


class ComputeHub:
    def __init__(self, client: httpx.AsyncClient, settings: Settings) -> None:
        self._client = client
        self._settings = settings
        self._models: frozenset[str] | None = None
        self._models_checked_at = float("-inf")

    async def available_models(self) -> frozenset[str] | None:
        """Return the model ids that the gateway lists, or None when it cannot say."""
        now = time.monotonic()
        if now - self._models_checked_at < _MODELS_TTL_SECONDS:
            return self._models
        self._models_checked_at = now
        try:
            response = await self._client.get("/v1/models", timeout=10.0)
            response.raise_for_status()
            entries = response.json().get("data", [])
            self._models = frozenset(str(entry["id"]) for entry in entries if "id" in entry)
        except (httpx.HTTPError, ValueError, TypeError, AttributeError) as error:
            logger.warning("Daftar model tidak bisa diambil: %s", type(error).__name__)
            self._models = None
        return self._models

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed texts through the native Ollama route and return unit-length vectors.

        The OpenAI-compatible /v1/embeddings route of the gateway rejects every
        request, so this method calls /api/embed.
        """
        payload = {"model": self._settings.embed_model, "input": list(texts)}
        response = await self._post_with_retry("/api/embed", payload)
        try:
            vectors = response.json()["embeddings"]
        except (ValueError, KeyError, TypeError) as error:
            raise UpstreamError("Server AI mengirim jawaban embedding yang tidak dikenali.") from error
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise UpstreamError("Server AI mengirim jumlah embedding yang tidak sesuai.")
        return [_normalize(vector) for vector in vectors]

    async def stream_chat(
        self, model: str, messages: Sequence[dict[str, str]]
    ) -> AsyncGenerator[ChatEvent, None]:
        payload = {
            "model": model,
            "messages": list(messages),
            "stream": True,
            "stream_options": {"include_usage": True},
            "max_tokens": self._settings.max_answer_tokens,
        }
        delay = _BUSY_DELAY_SECONDS
        for attempt in range(_BUSY_RETRIES):
            try:
                async with self._client.stream("POST", "/v1/chat/completions", json=payload) as response:
                    if response.status_code == 429 and attempt < _BUSY_RETRIES - 1:
                        await response.aread()
                    elif response.status_code >= 400:
                        body = await response.aread()
                        raise _error_for(response.status_code, body)
                    else:
                        async for line in response.aiter_lines():
                            for event in _parse_stream_line(line):
                                yield event
                        return
            except httpx.TimeoutException as error:
                raise UpstreamError("Server AI tidak merespons. Coba lagi sebentar.", 504) from error
            except httpx.HTTPError as error:
                logger.warning("Koneksi ke server AI gagal: %s", type(error).__name__)
                raise UpstreamError("Koneksi ke server AI terputus. Coba lagi.") from error
            yield ChatEvent("busy")
            await asyncio.sleep(delay)
            delay = min(delay * 1.5, _BUSY_MAX_DELAY_SECONDS)

    async def _post_with_retry(self, path: str, payload: dict[str, Any]) -> httpx.Response:
        delay = _BUSY_DELAY_SECONDS
        for attempt in range(_BUSY_RETRIES):
            try:
                response = await self._client.post(path, json=payload)
            except httpx.TimeoutException as error:
                raise UpstreamError("Server AI tidak merespons. Coba lagi sebentar.", 504) from error
            except httpx.HTTPError as error:
                logger.warning("Koneksi ke server AI gagal: %s", type(error).__name__)
                raise UpstreamError("Koneksi ke server AI terputus. Coba lagi.") from error
            if response.status_code == 429 and attempt < _BUSY_RETRIES - 1:
                await asyncio.sleep(delay)
                delay = min(delay * 1.5, _BUSY_MAX_DELAY_SECONDS)
                continue
            if response.status_code >= 400:
                raise _error_for(response.status_code, response.content)
            return response
        raise UpstreamError("Server AI sedang penuh. Coba lagi sebentar.", 503)


def encode_vector(vector: Sequence[float]) -> str:
    """Pack a vector as base64 of little-endian float32 values."""
    return base64.b64encode(struct.pack(f"<{len(vector)}f", *vector)).decode("ascii")


def _normalize(vector: Any) -> list[float]:
    if not isinstance(vector, list) or not vector:
        raise UpstreamError("Server AI mengirim embedding kosong.")
    try:
        values = [float(value) for value in vector]
    except (TypeError, ValueError) as error:
        raise UpstreamError("Server AI mengirim embedding yang tidak berupa angka.") from error
    norm = math.sqrt(sum(value * value for value in values))
    if not math.isfinite(norm) or norm == 0.0:
        raise UpstreamError("Server AI mengirim embedding yang tidak sah.")
    return [value / norm for value in values]


def _error_for(status: int, body: bytes) -> UpstreamError:
    # The body may quote what a user wrote, so the log records its size only.
    logger.warning("Server AI membalas %s (%d bita)", status, len(body))
    if status in (401, 403):
        return UpstreamError("Server AI menolak akses untuk model ini.", 502)
    if status == 404:
        return UpstreamError("Model tidak ditemukan di server AI.", 502)
    if status == 429:
        return UpstreamError("Server AI sedang penuh. Coba lagi sebentar.", 503)
    if status >= 500:
        return UpstreamError("Server AI sedang bermasalah. Coba lagi nanti.", 502)
    return UpstreamError("Server AI menolak permintaan ini.", 502)


def _parse_stream_line(line: str) -> list[ChatEvent]:
    if not line.startswith("data:"):
        return []
    data = line[5:].strip()
    if not data or data == "[DONE]":
        return []
    try:
        chunk = json.loads(data)
    except ValueError:
        return []
    if not isinstance(chunk, dict):
        return []
    usage = chunk.get("usage")
    if isinstance(usage, dict):
        return [ChatEvent("usage", usage=_usage_counts(usage, chunk.get("timings")))]
    choices = chunk.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return []
    delta = choices[0].get("delta")
    if not isinstance(delta, dict):
        return []
    events: list[ChatEvent] = []
    reasoning = delta.get("reasoning")
    if isinstance(reasoning, str) and reasoning:
        events.append(ChatEvent("reasoning", text=reasoning))
    content = delta.get("content")
    if isinstance(content, str) and content:
        events.append(ChatEvent("content", text=content))
    return events


def _usage_counts(usage: dict[str, Any], timings: Any) -> dict[str, int]:
    counts = {
        key: int(usage[key])
        for key in ("prompt_tokens", "completion_tokens", "total_tokens")
        if isinstance(usage.get(key), (int, float))
    }
    speed = timings.get("predicted_per_second") if isinstance(timings, dict) else None
    if isinstance(speed, (int, float)):
        counts["tokens_per_second"] = round(speed)
    return counts
