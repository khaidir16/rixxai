"""Shared fixtures: an app wired to a fake ComputeHub gateway."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace

import httpx
import pytest
from starlette.testclient import TestClient

from app.config import Settings
from app.main import create_app

TEST_KEY = "ch-ollama-test-key"
DIM = 8


def sse_body(*chunks: dict) -> bytes:
    lines = [f"data: {json.dumps(chunk)}\n\n" for chunk in chunks]
    return ("".join(lines) + "data: [DONE]\n\n").encode()


def content_chunk(text: str) -> dict:
    return {"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]}


def reasoning_chunk(text: str) -> dict:
    return {"choices": [{"index": 0, "delta": {"content": "", "reasoning": text}}]}


USAGE_CHUNK = {
    "choices": [],
    "usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17},
    "timings": {"predicted_per_second": 41.6},
}


@dataclass
class FakeGateway:
    """Records what the app sends upstream and replies with canned data."""

    models: list[str] = field(
        default_factory=lambda: [
            "gemma4-16k:latest",
            "qwen3-coder:30b",
            "translategemma:latest",
            "medgemma:4b",
            "medgemma1.5:4b",
            "bge-m3:latest",
        ]
    )
    chat_body: bytes = sse_body(content_chunk("Halo"), content_chunk(" dunia"), USAGE_CHUNK)
    chat_status: int = 200
    # Number of chat requests that the gateway answers with 429 before it accepts one.
    chat_busy_times: int = 0
    models_status: int = 200
    requests: list[httpx.Request] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/v1/models":
            data = [{"id": model} for model in self.models]
            return httpx.Response(self.models_status, json={"object": "list", "data": data})
        if path == "/v1/chat/completions":
            if self.chat_busy_times > 0:
                self.chat_busy_times -= 1
                return httpx.Response(429, json={"detail": "batas 2 permintaan bersamaan terlampaui"})
            if self.chat_status != 200:
                return httpx.Response(self.chat_status, json={"detail": "upstream secret detail"})
            return httpx.Response(200, content=self.chat_body, headers={"content-type": "text/event-stream"})
        if path == "/api/embed":
            texts = json.loads(request.content)["input"]
            vectors = [[float(len(text) % 7 + 1)] + [0.5] * (DIM - 1) for text in texts]
            return httpx.Response(200, json={"model": "bge-m3:latest", "embeddings": vectors})
        return httpx.Response(404, json={"error": "not found"})

    def sent_json(self, path: str) -> list[dict]:
        return [json.loads(r.content) for r in self.requests if r.url.path == path]


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway()


@pytest.fixture
def settings() -> Settings:
    return Settings(api_key=TEST_KEY, base_url="https://gateway.test")


@pytest.fixture
def make_client(gateway: FakeGateway, settings: Settings) -> Iterator[Callable[..., TestClient]]:
    clients: list[TestClient] = []

    def build(**overrides: object) -> TestClient:
        app = create_app(replace(settings, **overrides), transport=httpx.MockTransport(gateway.handle))
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        return client

    yield build
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client()


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.strip().split("\n\n"):
        name, data = "", {}
        for line in block.split("\n"):
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        events.append((name, data))
    return events


def chat_payload(**overrides: object) -> dict:
    payload = {
        "model": "gemma4-16k:latest",
        "persona": "umum",
        "messages": [{"role": "user", "content": "Halo"}],
    }
    return {**payload, **overrides}
