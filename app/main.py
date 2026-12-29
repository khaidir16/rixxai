"""Application factory.

Run with: uvicorn app.main:create_app --factory
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
import httpx
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from app.config import Settings, load_dotenv
from app.errors import register_error_handlers
from app.gate import ConcurrencyGate
from app.middleware import RequestGuardMiddleware, SecurityHeadersMiddleware
from app.ratelimit import RateLimiter
from app.routes import router
from app.upstream import ComputeHub

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def create_app(
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Build the app. Tests pass `transport` to stand in for the gateway."""
    if settings is None:
        load_dotenv()
        settings = Settings.from_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx logs each request line at INFO, which would flood the log during streaming.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        timeout = httpx.Timeout(settings.upstream_timeout_seconds, connect=10.0, pool=10.0)
        async with httpx.AsyncClient(
            base_url=settings.base_url,
            headers={"Authorization": f"Bearer {settings.api_key}"},
            timeout=timeout,
            transport=transport,
        ) as client:
            app.state.hub = ComputeHub(client, settings)
            # One parser at a time keeps the memory of the parsing child within a small instance.
            app.state.extraction_limiter = anyio.CapacityLimiter(1)
            yield

    app = FastAPI(title=settings.app_name, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.gate = ConcurrencyGate(settings.max_concurrency, settings.max_queue)
    app.state.limiter = RateLimiter()
    app.state.open_tickets = Counter()
    register_error_handlers(app)
    app.include_router(router)
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    # Middleware added later wraps middleware added earlier.
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(RequestGuardMiddleware, max_upload_bytes=settings.max_upload_bytes)
    app.add_middleware(SecurityHeadersMiddleware, frame_ancestors=settings.frame_ancestors)
    return app
