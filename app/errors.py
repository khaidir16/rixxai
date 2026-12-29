"""API error type and the handlers that render errors as envelopes."""

from __future__ import annotations

import logging
from collections.abc import Mapping

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


class ApiError(Exception):
    """An expected failure with a message written for the person using the app."""

    def __init__(self, status: int, message: str, headers: Mapping[str, str] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.headers = dict(headers or {})


def _envelope(status: int, message: str, headers: Mapping[str, str] | None = None) -> JSONResponse:
    return JSONResponse(
        {"success": False, "data": None, "error": message},
        status_code=status,
        headers=dict(headers or {}),
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def handle_api_error(_: Request, error: ApiError) -> JSONResponse:
        return _envelope(error.status, error.message, error.headers)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(_: Request, error: RequestValidationError) -> JSONResponse:
        return _envelope(422, _validation_message(error))

    @app.exception_handler(StarletteHTTPException)
    async def handle_http(_: Request, error: StarletteHTTPException) -> JSONResponse:
        message = (
            "Halaman tidak ditemukan." if error.status_code == 404 else "Permintaan tidak bisa diproses."
        )
        return _envelope(error.status_code, message, error.headers)

    @app.exception_handler(Exception)
    async def handle_unexpected(_: Request, error: Exception) -> JSONResponse:
        logger.exception("Galat tak terduga: %s", type(error).__name__)
        # This response is sent from outside the header middleware.
        headers = {"cache-control": "no-store", "x-content-type-options": "nosniff"}
        return _envelope(500, "Terjadi galat di server. Coba lagi nanti.", headers)


def _validation_message(error: RequestValidationError) -> str:
    details = error.errors()
    if not details:
        return "Data kiriman tidak sah."
    first = details[0]
    field = ".".join(str(part) for part in first.get("loc", ()) if part != "body")
    reason = str(first.get("msg", "tidak sah")).removeprefix("Value error, ")
    return f"Data kiriman tidak sah ({field}): {reason}" if field else f"Data kiriman tidak sah: {reason}"
