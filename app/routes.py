"""HTTP routes of the API."""

from __future__ import annotations

import json
import logging
from collections import Counter
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import aclosing, asynccontextmanager
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends, File, Request, UploadFile

from app import catalog
from app.config import RateRule, Settings
from app.documents import UPLOAD_EXTENSIONS, DocumentError, chunk_text, extension_of, extract_text_isolated
from app.errors import ApiError
from app.gate import ConcurrencyGate, QueueFullError
from app.prompting import compose_messages
from app.ratelimit import RateLimiter, client_address, client_key
from app.reasoning import ReasoningSplitter
from app.schemas import (
    MAX_CONTEXT_CHARS,
    MAX_CONTEXT_ITEMS,
    MAX_CONVERSATION_CHARS,
    MAX_MESSAGE_CHARS,
    MAX_MESSAGES,
    ChatRequest,
    ConfigOut,
    DocumentOut,
    EmbedOut,
    EmbedRequest,
    Envelope,
    HealthOut,
    LimitsOut,
    ModelOut,
    PersonaOut,
)
from app.streaming import GuardedStream, with_heartbeat
from app.upstream import ChatEvent, ComputeHub, UpstreamError, encode_vector

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

_QUEUE_POLL_SECONDS = 2.0
_EMBED_BATCH = 16
# A comment in the event stream format, which clients ignore.
_HEARTBEAT = b": tunggu\n\n"
_QUEUE_FULL = "Antrean sedang penuh. Coba lagi beberapa saat lagi."
_QUEUE_SLOW = "Antrean terlalu lama. Coba lagi beberapa saat lagi."
_TOO_MANY_OPEN = "Tunggu jawaban sebelumnya selesai, lalu kirim lagi."


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_hub(request: Request) -> ComputeHub:
    return request.app.state.hub


def get_gate(request: Request) -> ConcurrencyGate:
    return request.app.state.gate


def get_limiter(request: Request) -> RateLimiter:
    return request.app.state.limiter


SettingsDep = Annotated[Settings, Depends(get_settings)]
HubDep = Annotated[ComputeHub, Depends(get_hub)]
GateDep = Annotated[ConcurrencyGate, Depends(get_gate)]


def rate_limited(bucket: str, pick_rule: Callable[[Settings], RateRule]) -> Callable[..., None]:
    # An async dependency runs on the event loop, where the limiter needs no lock.
    async def dependency(
        request: Request,
        settings: SettingsDep,
        limiter: Annotated[RateLimiter, Depends(get_limiter)],
    ) -> None:
        client = client_address(request, settings.trusted_proxy_hops)
        retry_after = limiter.check(bucket, client, pick_rule(settings))
        if retry_after > 0:
            seconds = max(int(retry_after + 0.999), 1)
            raise ApiError(
                429,
                f"Terlalu banyak permintaan. Coba lagi dalam {seconds} detik.",
                headers={"Retry-After": str(seconds)},
            )

    return dependency


def _release(open_tickets: Counter[str], client: str) -> None:
    open_tickets[client] -= 1
    if open_tickets[client] <= 0:
        del open_tickets[client]


@asynccontextmanager
async def upstream_slot(request: Request) -> AsyncIterator[None]:
    """Hold one upstream slot for a short call, counted against the caller like a chat answer."""
    settings: Settings = request.app.state.settings
    gate: ConcurrencyGate = request.app.state.gate
    open_tickets: Counter[str] = request.app.state.open_tickets
    client = client_key(client_address(request, settings.trusted_proxy_hops))
    if open_tickets[client] >= settings.max_tickets_per_client:
        raise ApiError(429, _TOO_MANY_OPEN)
    try:
        ticket = gate.enter()
    except QueueFullError as error:
        raise ApiError(503, _QUEUE_FULL) from error
    open_tickets[client] += 1
    try:
        if not ticket.granted and not await ticket.wait(settings.queue_timeout_seconds):
            raise ApiError(503, _QUEUE_SLOW)
        yield
    finally:
        gate.leave(ticket)
        _release(open_tickets, client)


@router.get("/health", response_model=Envelope[HealthOut])
async def health(request: Request, settings: SettingsDep, gate: GateDep) -> Envelope[HealthOut]:
    client = client_address(request, settings.trusted_proxy_hops)
    data = HealthOut(status="ok", active=gate.active, waiting=gate.waiting, client=client)
    return Envelope(success=True, data=data)


@router.get("/config", response_model=Envelope[ConfigOut])
async def config(settings: SettingsDep, hub: HubDep) -> Envelope[ConfigOut]:
    available = await hub.available_models()
    models = [model for model in catalog.MODELS if available is None or model.id in available]
    offered = {model.id for model in models}
    personas = [persona for persona in catalog.PERSONAS if persona.model in offered]
    data = ConfigOut(
        app_name=settings.app_name,
        models=[ModelOut(id=m.id, label=m.label, blurb=m.blurb, tag=m.tag) for m in models],
        personas=[
            PersonaOut(id=p.id, name=p.name, blurb=p.blurb, model=p.model, suggestions=list(p.suggestions))
            for p in personas
        ],
        limits=LimitsOut(
            max_upload_bytes=settings.max_upload_bytes,
            max_message_chars=MAX_MESSAGE_CHARS,
            max_conversation_chars=MAX_CONVERSATION_CHARS,
            max_messages=MAX_MESSAGES,
            max_context_items=MAX_CONTEXT_ITEMS,
            max_context_chars=MAX_CONTEXT_CHARS,
            upload_extensions=list(UPLOAD_EXTENSIONS),
        ),
    )
    return Envelope(success=True, data=data)


@router.post("/chat", dependencies=[Depends(rate_limited("chat", lambda s: s.chat_rate))])
async def chat(
    request: Request, body: ChatRequest, settings: SettingsDep, hub: HubDep, gate: GateDep
) -> GuardedStream:
    model = catalog.find_model(body.model)
    if model is None:
        raise ApiError(422, "Model tidak tersedia di aplikasi ini.")
    persona = catalog.find_persona(body.persona)
    if persona is None:
        raise ApiError(422, "Persona tidak dikenali.")
    messages = compose_messages(persona, model, body.messages, body.context)
    client = client_key(client_address(request, settings.trusted_proxy_hops))
    open_tickets: Counter[str] = request.app.state.open_tickets

    async def events() -> AsyncGenerator[bytes, None]:
        # Tickets are counted and taken inside the generator, so that a response
        # that never starts streaming holds nothing. The cap per client keeps one
        # visitor from filling both slots and the whole waiting line.
        if open_tickets[client] >= settings.max_tickets_per_client:
            yield _sse("error", {"message": _TOO_MANY_OPEN})
            return
        try:
            ticket = gate.enter()
        except QueueFullError:
            yield _sse("error", {"message": _QUEUE_FULL})
            return
        open_tickets[client] += 1
        try:
            waited = 0.0
            while not ticket.granted:
                yield _sse("queued", {"position": gate.position(ticket)})
                if await ticket.wait(_QUEUE_POLL_SECONDS):
                    break
                waited += _QUEUE_POLL_SECONDS
                if waited >= settings.queue_timeout_seconds:
                    yield _sse("error", {"message": _QUEUE_SLOW})
                    return
            yield _sse("start", {"model": model.id})
            splitter = ReasoningSplitter()
            usage: dict[str, int] = {}
            # Closing the upstream stream here ends the upstream request at once.
            answer = hub.stream_chat(model.id, messages)
            async with aclosing(with_heartbeat(answer, settings.heartbeat_seconds)) as stream:
                async for event in stream:
                    if event is None:
                        yield _HEARTBEAT
                        continue
                    if event.kind == "usage":
                        usage = event.usage
                        continue
                    if event.kind == "busy":
                        # Position 0 means the wait is at the gateway, where no place number exists.
                        yield _sse("queued", {"position": 0})
                        continue
                    for chunk in _split(event, splitter):
                        yield chunk
            for kind, text in splitter.flush():
                yield _sse(kind, {"text": text})
            yield _sse("done", {"usage": usage})
        except UpstreamError as error:
            yield _sse("error", {"message": error.public_message})
        finally:
            gate.leave(ticket)
            _release(open_tickets, client)

    return GuardedStream(events(), settings.stream_send_timeout_seconds, settings.stream_deadline_seconds)


@router.post(
    "/embeddings",
    response_model=Envelope[EmbedOut],
    dependencies=[Depends(rate_limited("embed", lambda s: s.embed_rate))],
)
async def embeddings(request: Request, body: EmbedRequest, hub: HubDep) -> Envelope[EmbedOut]:
    try:
        async with upstream_slot(request):
            vectors = await hub.embed(body.texts)
    except UpstreamError as error:
        raise ApiError(error.status, error.public_message) from error
    data = EmbedOut(dim=len(vectors[0]), vectors=[encode_vector(vector) for vector in vectors])
    return Envelope(success=True, data=data)


@router.post(
    "/documents",
    response_model=Envelope[DocumentOut],
    dependencies=[Depends(rate_limited("document", lambda s: s.document_rate))],
)
async def documents(
    request: Request,
    file: Annotated[UploadFile, File()],
    settings: SettingsDep,
    hub: HubDep,
) -> Envelope[DocumentOut]:
    name = (file.filename or "dokumen").replace("\\", "/").rsplit("/", 1)[-1][:120]
    if extension_of(name) not in UPLOAD_EXTENSIONS:
        allowed = ", ".join(UPLOAD_EXTENSIONS)
        raise ApiError(415, f"Jenis berkas tidak didukung. Unggah berkas {allowed}.")
    limiter: anyio.CapacityLimiter = request.app.state.extraction_limiter
    if limiter.statistics().tasks_waiting >= settings.max_waiting_extractions:
        raise ApiError(503, "Banyak dokumen sedang dibaca. Coba lagi sebentar.")
    # The file is read into memory only once a parser is free, so waiting uploads stay on disk.
    async with limiter:
        payload = await file.read(settings.max_upload_bytes + 1)
        if len(payload) > settings.max_upload_bytes:
            megabytes = settings.max_upload_bytes // (1024 * 1024)
            raise ApiError(413, f"Berkas terlalu besar. Batasnya {megabytes} MB.")
        try:
            text, cut = await anyio.to_thread.run_sync(extract_text_isolated, name, payload)
        except DocumentError as error:
            raise ApiError(422, str(error)) from error
        finally:
            del payload
    chunked = chunk_text(text, settings.max_chunks)
    vectors: list[list[float]] = []
    try:
        for start in range(0, len(chunked.chunks), _EMBED_BATCH):
            batch = chunked.chunks[start : start + _EMBED_BATCH]
            async with upstream_slot(request):
                vectors.extend(await hub.embed(batch))
    except UpstreamError as error:
        raise ApiError(error.status, error.public_message) from error
    data = DocumentOut(
        name=name,
        chars=chunked.chars,
        dim=len(vectors[0]),
        chunks=list(chunked.chunks),
        vectors=[encode_vector(vector) for vector in vectors],
        truncated=chunked.truncated or cut,
    )
    return Envelope(success=True, data=data)


def _split(event: ChatEvent, splitter: ReasoningSplitter) -> list[bytes]:
    if event.kind == "reasoning":
        return [_sse("reasoning", {"text": event.text})]
    return [_sse(kind, {"text": text}) for kind, text in splitter.feed(event.text)]


def _sse(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()
