"""ASGI middleware: response headers and request body limits."""

from __future__ import annotations

import json

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

NO_FRAMING = "'none'"


def content_security_policy(frame_ancestors: str = NO_FRAMING) -> str:
    return "; ".join(
        (
            "default-src 'self'",
            "script-src 'self'",
            "style-src 'self'",
            "img-src 'self' data: blob:",
            "font-src 'self'",
            "connect-src 'self'",
            f"frame-ancestors {frame_ancestors}",
            "object-src 'none'",
            "base-uri 'self'",
            "form-action 'self'",
        )
    )


CONTENT_SECURITY_POLICY = content_security_policy()

_SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "strict-origin-when-cross-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
    "cross-origin-opener-policy": "same-origin",
}
_LONG_CACHE_PREFIXES = ("/vendor/", "/fonts/")
_SHORT_CACHE_PREFIXES = ("/js/", "/styles/", "/favicon.svg")
_JSON_BODY_LIMIT = 512 * 1024
_MULTIPART_OVERHEAD = 64 * 1024


class SecurityHeadersMiddleware:
    """Add security and cache headers to every HTTP response."""

    def __init__(self, app: ASGIApp, frame_ancestors: str = NO_FRAMING) -> None:
        self.app = app
        self._headers = {
            **_SECURITY_HEADERS,
            "content-security-policy": content_security_policy(frame_ancestors),
        }
        # X-Frame-Options cannot name an allowed site, so it is sent only when framing is off.
        if frame_ancestors == NO_FRAMING:
            self._headers["x-frame-options"] = "DENY"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path: str = scope["path"]
        secure = Headers(scope=scope).get("x-forwarded-proto", scope.get("scheme", "http")) == "https"

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in self._headers.items():
                    headers[name] = value
                if secure:
                    headers["strict-transport-security"] = "max-age=31536000; includeSubDomains"
                if "cache-control" not in headers:
                    headers["cache-control"] = _cache_policy(path)
                if scope["method"] in ("GET", "HEAD") and message["status"] == 200:
                    edge = _edge_cache_policy(path)
                    if edge is not None:
                        headers["vercel-cdn-cache-control"] = edge
            await send(message)

        await self.app(scope, receive, send_with_headers)


def _edge_cache_policy(path: str) -> str | None:
    """Return how long Vercel may keep a response at its edge, or None for never.

    Only Vercel reads this header, and each deployment starts with an empty cache.
    """
    if path == "/api/config":
        # The same for every visitor, and slow to build because it asks the gateway.
        return "max-age=60, stale-while-revalidate=3600"
    if path.startswith("/api/"):
        return None
    return "max-age=86400"


def _cache_policy(path: str) -> str:
    if path.startswith("/api/"):
        return "no-store"
    if path.startswith(_LONG_CACHE_PREFIXES):
        return "public, max-age=604800"
    if path.startswith(_SHORT_CACHE_PREFIXES):
        # App files carry no version in their name, so they are cached for minutes only.
        return "public, max-age=600"
    # The page itself is revalidated on each load through its ETag.
    return "no-cache"


class _BodyTooLarge(Exception):
    pass


class RequestGuardMiddleware:
    """Reject cross-site API posts and request bodies above the size that each route accepts."""

    def __init__(self, app: ASGIApp, max_upload_bytes: int) -> None:
        self.app = app
        self._upload_limit = max_upload_bytes + _MULTIPART_OVERHEAD

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        # Browsers label each request with its origin relation. Another site must not
        # be able to spend a visitor's quota by posting a form to this API.
        if headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
            await _send_error(send, 403, "Permintaan dari situs lain ditolak.")
            return
        limit = self._upload_limit if scope["path"] == "/api/documents" else _JSON_BODY_LIMIT
        declared = headers.get("content-length")
        if declared is not None and (not declared.isdigit() or int(declared) > limit):
            await _send_too_large(send)
            return

        received = 0
        exceeded = False
        rejected = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    raise _BodyTooLarge
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal rejected
            if not exceeded:
                await send(message)
            elif not rejected:
                # The framework turns the aborted read into its own error
                # response, which this branch replaces.
                rejected = True
                await _send_too_large(send)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except _BodyTooLarge:
            if not rejected:
                await _send_too_large(send)


async def _send_too_large(send: Send) -> None:
    await _send_error(send, 413, "Ukuran kiriman melebihi batas.")


async def _send_error(send: Send, status: int, message: str) -> None:
    body = json.dumps({"success": False, "data": None, "error": message}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
