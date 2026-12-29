"""Request and response models of the HTTP API."""

from __future__ import annotations

from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_MESSAGES = 60
MAX_MESSAGE_CHARS = 24_000
MAX_CONVERSATION_CHARS = 60_000
MAX_CONTEXT_ITEMS = 8
MAX_CONTEXT_CHARS = 2_500
MAX_EMBED_TEXTS = 4
MAX_EMBED_CHARS = 2_000

T = TypeVar("T")


class Envelope(BaseModel, Generic[T]):
    """Shape shared by every JSON response of the API."""

    success: bool
    data: T | None = None
    error: str | None = None


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)


class ContextItem(BaseModel):
    """A document excerpt that the client retrieved for the latest question."""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=MAX_CONTEXT_CHARS)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = Field(min_length=1, max_length=200)
    persona: str = Field(min_length=1, max_length=40)
    messages: list[ChatMessage] = Field(min_length=1, max_length=MAX_MESSAGES)
    context: list[ContextItem] = Field(default_factory=list, max_length=MAX_CONTEXT_ITEMS)

    @model_validator(mode="after")
    def _check_conversation(self) -> ChatRequest:
        if self.messages[-1].role != "user":
            raise ValueError("pesan terakhir harus dari pengguna")
        total = sum(len(message.content) for message in self.messages)
        if total > MAX_CONVERSATION_CHARS:
            raise ValueError("percakapan terlalu panjang, mulai percakapan baru")
        return self


class EmbedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    texts: list[str] = Field(min_length=1, max_length=MAX_EMBED_TEXTS)

    @model_validator(mode="after")
    def _check_texts(self) -> EmbedRequest:
        for text in self.texts:
            if not text.strip():
                raise ValueError("teks tidak boleh kosong")
            if len(text) > MAX_EMBED_CHARS:
                raise ValueError("teks terlalu panjang")
        return self


class ModelOut(BaseModel):
    id: str
    label: str
    blurb: str
    tag: str


class PersonaOut(BaseModel):
    id: str
    name: str
    blurb: str
    model: str
    suggestions: list[str]


class LimitsOut(BaseModel):
    max_upload_bytes: int
    max_message_chars: int
    max_conversation_chars: int
    max_messages: int
    max_context_items: int
    max_context_chars: int
    upload_extensions: list[str]


class ConfigOut(BaseModel):
    app_name: str
    models: list[ModelOut]
    personas: list[PersonaOut]
    limits: LimitsOut


class EmbedOut(BaseModel):
    dim: int
    # Unit-length vectors, each encoded as base64 of little-endian float32.
    vectors: list[str]


class DocumentOut(BaseModel):
    name: str
    chars: int
    dim: int
    chunks: list[str]
    vectors: list[str]
    # True when the document held more text than the chunk limit allows.
    truncated: bool


class HealthOut(BaseModel):
    status: str
    active: int
    waiting: int
    # The caller's address as the rate limiter sees it, to verify TRUSTED_PROXY_HOPS.
    client: str
