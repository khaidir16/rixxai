"""A stand-in for the ComputeHub gateway that streams canned answers slowly enough to watch."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable

import httpx

MODELS = (
    "gemma4-16k:latest",
    "gemma4:latest",
    "gemma3:27b",
    "qwen3.6:latest",
    "gpt-oss:latest",
    "qwen2.5:7b-instruct",
    "llama3.2:latest",
    "qwen3-coder:30b",
    "hf.co/gmonsoon/gemma2-9b-cpt-sahabatai-v1-instruct-GGUF:Q8_0",
    "medgemma:4b",
    "medgemma1.5:4b",
    "translategemma:latest",
    "bge-m3:latest",
)

ANSWER = """Berikut ringkasannya.

## Tiga bentuk normal

1. **1NF** menghapus kelompok berulang, sehingga tiap sel berisi satu nilai.
2. **2NF** menghapus ketergantungan parsial pada kunci gabungan.
3. **3NF** menghapus ketergantungan transitif antarkolom bukan kunci.

| Bentuk | Yang dihapus |
| --- | --- |
| 1NF | Kelompok berulang |
| 2NF | Ketergantungan parsial |

```sql
SELECT nama, SUM(total) AS belanja
FROM pesanan
GROUP BY nama
ORDER BY belanja DESC
LIMIT 5;
```

Gunakan `EXPLAIN` untuk memeriksa rencana kueri.
"""

HOSTILE_ANSWER = (
    'Teks aman.\n\n<img src=x onerror="window.__xss=1">\n\n<script>window.__xss=1</script>\n\n'
    "[tautan jahat](javascript:window.__xss=1) dan [tautan baik](https://example.com)\n\n"
    "![gambar](https://example.com/lacak.png)"
)

DIM = 16


def _chunk(delta: dict) -> bytes:
    return f"data: {json.dumps({'choices': [{'index': 0, 'delta': delta}]})}\n\n".encode()


class SlowStream(httpx.AsyncByteStream):
    def __init__(self, model: str, delay: float, answer: str = ANSWER) -> None:
        self._model = model
        self._delay = delay
        self._answer = answer

    async def __aiter__(self) -> AsyncIterator[bytes]:
        await asyncio.sleep(self._delay * 6)
        if self._model == "qwen3.6:latest":
            for word in ["Pengguna", "meminta", "ringkasan,", "jadi", "saya", "susun", "tiga", "butir."]:
                yield _chunk({"content": "", "reasoning": word + " "})
                # Reasoning lasts long enough for a test to see the status line.
                await asyncio.sleep(self._delay * 5)
        for index in range(0, len(self._answer), 6):
            yield _chunk({"content": self._answer[index : index + 6]})
            await asyncio.sleep(self._delay)
        usage = {"prompt_tokens": 40, "completion_tokens": 120, "total_tokens": 160}
        timings = {"predicted_per_second": 58.2}
        yield f"data: {json.dumps({'choices': [], 'usage': usage, 'timings': timings})}\n\n".encode()
        yield b"data: [DONE]\n\n"


def make_handler(delay: float = 0.02) -> Callable[[httpx.Request], Awaitable[httpx.Response]]:
    def _embedding(text: str) -> list[float]:
        vector = [0.01] * DIM
        for index, char in enumerate(text.lower()):
            vector[(ord(char) + index) % DIM] += 1.0
        return vector

    async def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": model} for model in MODELS]})
        if path == "/api/embed":
            texts = json.loads(request.content)["input"]
            return httpx.Response(200, json={"embeddings": [_embedding(text) for text in texts]})
        if path == "/v1/chat/completions":
            body = json.loads(request.content)
            question = body["messages"][-1]["content"]
            if "gagal" in question:
                return httpx.Response(500, json={"detail": "boom"})
            answer = HOSTILE_ANSWER if "xss" in question else ANSWER
            return httpx.Response(200, stream=SlowStream(body["model"], delay, answer))
        return httpx.Response(404)

    return handle
