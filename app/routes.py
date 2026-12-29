"""HTTP routes of the API."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import StreamingResponse

from app import catalog
from app.config import RateRule, Settings
from app.documents import UPLOAD_EXTENSIONS, DocumentError, chunk_text, extension_of, extract_text
from app.errors import ApiError
from app.gate import ConcurrencyGate, QueueFullError
from app.prompting import compose_messages
from app.ratelimit import RateLimiter, client_address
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
from app.upstream import ChatEvent, ComputeHub, UpstreamError, encode_vector

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

_QUEUE_POLL_SECONDS = 2.0
_EMBED_BATCH = 16
_QUEUE_FULL = "Antrean sedang penuh. Coba lagi beberapa saat lagi."
_QUEUE_SLOW = "Antrean terlalu lama. Coba lagi beberapa saat lagi."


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
    def dependency(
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


@asynccontextmanager
async def upstream_slot(gate: ConcurrencyGate, max_wait_seconds: float) -> AsyncIterator[None]:
    try:
        ticket = gate.enter()
    except QueueFullError as error:
        raise ApiError(503, _QUEUE_FULL) from error
    try:
        if not ticket.granted and not await ticket.wait(max_wait_seconds):
            raise ApiError(503, _QUEUE_SLOW)
        yield
    finally:
        gate.leave(ticket)


@router.get("/health", response_model=Envelope[HealthOut])
async def health(gate: GateDep) -> Envelope[HealthOut]:
    return Envelope(success=True, data=HealthOut(status="ok", active=gate.active, waiting=gate.waiting))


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
async def chat(body: ChatRequest, settings: SettingsDep, hub: HubDep, gate: GateDep) -> StreamingResponse:
    model = catalog.find_model(body.model)
    if model is None:
        raise ApiError(422, "Model tidak tersedia di aplikasi ini.")
    persona = catalog.find_persona(body.persona)
    if persona is None:
        raise ApiError(422, "Persona tidak dikenali.")
    messages = compose_messages(persona, model, body.messages, body.context)

    async def events() -> AsyncIterator[bytes]:
        # The slot is taken inside the generator so that a response that never
        # starts streaming cannot hold a slot.
        try:
            ticket = gate.enter()
        except QueueFullError:
            yield _sse("error", {"message": _QUEUE_FULL})
            return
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
            async for event in hub.stream_chat(model.id, messages):
                if event.kind == "usage":
                    usage = event.usage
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

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/embeddings",
    response_model=Envelope[EmbedOut],
    dependencies=[Depends(rate_limited("embed", lambda s: s.embed_rate))],
)
async def embeddings(
    body: EmbedRequest, settings: SettingsDep, hub: HubDep, gate: GateDep
) -> Envelope[EmbedOut]:
    try:
        async with upstream_slot(gate, settings.queue_timeout_seconds):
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
    file: Annotated[UploadFile, File()],
    settings: SettingsDep,
    hub: HubDep,
    gate: GateDep,
) -> Envelope[DocumentOut]:
    name = (file.filename or "dokumen").replace("\\", "/").rsplit("/", 1)[-1][:120]
    if extension_of(name) not in UPLOAD_EXTENSIONS:
        allowed = ", ".join(UPLOAD_EXTENSIONS)
        raise ApiError(415, f"Jenis berkas tidak didukung. Unggah berkas {allowed}.")
    payload = await file.read(settings.max_upload_bytes + 1)
    if len(payload) > settings.max_upload_bytes:
        megabytes = settings.max_upload_bytes // (1024 * 1024)
        raise ApiError(413, f"Berkas terlalu besar. Batasnya {megabytes} MB.")
    try:
        text = await anyio.to_thread.run_sync(extract_text, name, payload)
    except DocumentError as error:
        raise ApiError(422, str(error)) from error
    chunked = chunk_text(text, settings.max_chunks)
    vectors: list[list[float]] = []
    try:
        for start in range(0, len(chunked.chunks), _EMBED_BATCH):
            batch = chunked.chunks[start : start + _EMBED_BATCH]
            async with upstream_slot(gate, settings.queue_timeout_seconds):
                vectors.extend(await hub.embed(batch))
    except UpstreamError as error:
        raise ApiError(error.status, error.public_message) from error
    data = DocumentOut(
        name=name,
        chars=chunked.chars,
        dim=len(vectors[0]),
        chunks=list(chunked.chunks),
        vectors=[encode_vector(vector) for vector in vectors],
        truncated=chunked.truncated,
    )
    return Envelope(success=True, data=data)


def _split(event: ChatEvent, splitter: ReasoningSplitter) -> list[bytes]:
    if event.kind == "reasoning":
        return [_sse("reasoning", {"text": event.text})]
    return [_sse(kind, {"text": text}) for kind, text in splitter.feed(event.text)]


def _sse(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()
