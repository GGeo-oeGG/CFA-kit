"""Ошибки домена и единая обертка ошибки, которую возвращают все эндпоинты.

Сервисы выбрасывают их вместо `fastapi.HTTPException`, чтобы бизнес-слой не
зависел от фреймворка, а юнит-тест мог проверять исключение без HTTP-клиента.
Обработчики в `register_error_handlers` превращают их в JSON.
"""

from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class DomainError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class NotFound(DomainError):
    status_code = 404
    code = "not_found"


class Conflict(DomainError):
    status_code = 409
    code = "conflict"


class Unauthorized(DomainError):
    status_code = 401
    code = "unauthorized"


class Forbidden(DomainError):
    status_code = 403
    code = "forbidden"


def _envelope(code: str, detail: str, **extra: Any) -> dict[str, Any]:
    return {"error": {"code": code, "detail": detail, **extra}}


async def _domain_error_handler(_: Request, exc: Exception) -> JSONResponse:
    error = cast(DomainError, exc)
    headers = {"WWW-Authenticate": "Bearer"} if isinstance(error, Unauthorized) else None
    return JSONResponse(
        status_code=error.status_code,
        content=_envelope(error.code, error.detail),
        headers=headers,
    )


async def _validation_error_handler(_: Request, exc: Exception) -> JSONResponse:
    error = cast(RequestValidationError, exc)
    return JSONResponse(
        status_code=422,
        content=_envelope(
            "validation_error",
            "request validation failed",
            fields=jsonable_encoder(error.errors()),
        ),
    )


async def _http_error_handler(_: Request, exc: Exception) -> JSONResponse:
    error = cast(StarletteHTTPException, exc)
    detail = error.detail if isinstance(error.detail, str) else "request failed"
    return JSONResponse(
        status_code=error.status_code,
        content=_envelope("http_error", detail),
        headers=dict(error.headers or {}),
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _domain_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
