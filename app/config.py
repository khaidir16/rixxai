"""Runtime settings, read once from environment variables."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

DEFAULT_BASE_URL = "https://computehub.lab.if.unismuh.ac.id"
_FRAME_SOURCE = re.compile(r"^(?:'none'|'self'|https://(?:\*\.)?[A-Za-z0-9.-]+(?::\d+)?)$")


class ConfigError(RuntimeError):
    """Raised when a required setting is missing or malformed."""


@dataclass(frozen=True)
class RateRule:
    """Allow `limit` requests per client within `window_seconds`."""

    limit: int
    window_seconds: float


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str = DEFAULT_BASE_URL
    app_name: str = "RixxAI"
    # The gateway rejects a third simultaneous request for one key.
    max_concurrency: int = 2
    max_queue: int = 24
    queue_timeout_seconds: float = 180.0
    upstream_timeout_seconds: float = 300.0
    # A client that reads nothing for this long loses its stream.
    stream_send_timeout_seconds: float = 30.0
    # Loading a model keeps the upstream silent for up to a minute. A comment line
    # at this interval keeps browsers and mobile networks from dropping the stream.
    heartbeat_seconds: float = 5.0
    stream_deadline_seconds: float = 360.0
    # Answers, queued or streaming, that one client may have open at once.
    max_tickets_per_client: int = 3
    max_answer_tokens: int = 4096
    max_waiting_extractions: int = 4
    # Sites that may show the app in a frame, as a CSP frame-ancestors value.
    frame_ancestors: str = "'none'"
    # Number of reverse proxies in front of the app that append to X-Forwarded-For.
    trusted_proxy_hops: int = 0
    chat_rate: RateRule = RateRule(20, 60.0)
    embed_rate: RateRule = RateRule(40, 60.0)
    document_rate: RateRule = RateRule(6, 600.0)
    max_upload_bytes: int = 10 * 1024 * 1024
    max_chunks: int = 240
    embed_model: str = "bge-m3:latest"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        source = os.environ if env is None else env
        api_key = source.get("COMPUTEHUB_API_KEY", "").strip()
        if not api_key:
            raise ConfigError(
                "COMPUTEHUB_API_KEY belum diisi. Salin .env.example menjadi .env "
                "atau atur variabel lingkungan itu di layanan hosting."
            )
        return cls(
            api_key=api_key,
            base_url=source.get("COMPUTEHUB_BASE_URL", DEFAULT_BASE_URL).rstrip("/"),
            app_name=source.get("APP_NAME", "RixxAI").strip() or "RixxAI",
            max_concurrency=_positive_int(source, "MAX_CONCURRENCY", 2),
            max_queue=_positive_int(source, "MAX_QUEUE", 24),
            trusted_proxy_hops=_non_negative_int(source, "TRUSTED_PROXY_HOPS", 0),
            chat_rate=RateRule(_positive_int(source, "CHAT_RATE_PER_MINUTE", 20), 60.0),
            embed_rate=RateRule(_positive_int(source, "EMBED_RATE_PER_MINUTE", 40), 60.0),
            document_rate=RateRule(_positive_int(source, "DOCUMENT_RATE_PER_10_MINUTES", 6), 600.0),
            max_tickets_per_client=_positive_int(source, "MAX_TICKETS_PER_CLIENT", 3),
            frame_ancestors=_frame_ancestors(source.get("FRAME_ANCESTORS", "")),
            max_upload_bytes=_positive_int(source, "MAX_UPLOAD_MB", 10) * 1024 * 1024,
            stream_deadline_seconds=float(_positive_int(source, "STREAM_DEADLINE_SECONDS", 360)),
        )


def _frame_ancestors(raw: str) -> str:
    sources = raw.split()
    if not sources:
        return "'none'"
    for source in sources:
        if not _FRAME_SOURCE.match(source):
            raise ConfigError(
                f"FRAME_ANCESTORS berisi {source!r}. Isi dengan 'none', 'self', atau alamat https."
            )
    return " ".join(sources)


def _non_negative_int(source: Mapping[str, str], name: str, default: int) -> int:
    raw = source.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as error:
        raise ConfigError(f"{name} harus berupa bilangan bulat, bukan {raw!r}.") from error
    if value < 0:
        raise ConfigError(f"{name} tidak boleh negatif.")
    return value


def _positive_int(source: Mapping[str, str], name: str, default: int) -> int:
    value = _non_negative_int(source, name, default)
    if value == 0:
        raise ConfigError(f"{name} harus lebih besar dari nol.")
    return value


def load_dotenv(path: str = ".env") -> None:
    """Copy KEY=VALUE lines of a local .env file into the environment.

    Variables that the environment already defines keep their value.
    """
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except FileNotFoundError:
        return
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))
