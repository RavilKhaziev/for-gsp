from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger(__name__)


class ApiError(Exception):
    """Ошибка уровня API с единым форматом ответа."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        retry_after_seconds: float | None = None,
        details: list[dict[str, str]] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds
        self.details = details


def _correlation_id(request: Request) -> str:
    return getattr(request.state, "correlation_id", "-")


def _error_body(
    code: str,
    message: str,
    correlation_id: str,
    *,
    retryable: bool = False,
    retry_after_seconds: float | None = None,
    details: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {
        "code": code,
        "message": message,
        "retryable": retryable,
        "retry_after_seconds": retry_after_seconds,
    }
    if details:
        error["details"] = details
    return {"error": error, "correlation_id": correlation_id}


def install_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, error: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=error.status_code,
            content=_error_body(
                error.code,
                error.message,
                _correlation_id(request),
                retryable=error.retryable,
                retry_after_seconds=error.retry_after_seconds,
                details=error.details,
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, error: RequestValidationError
    ) -> JSONResponse:
        details: list[dict[str, str]] = []
        for item in error.errors():
            field = ".".join(
                str(part) for part in item.get("loc", ()) if part != "body"
            )
            details.append({"field": field or "request", "message": item["msg"]})

        return JSONResponse(
            status_code=400,
            content=_error_body(
                "INVALID_REQUEST",
                "Некорректные параметры запроса",
                _correlation_id(request),
                details=details,
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(
        request: Request, error: StarletteHTTPException
    ) -> JSONResponse:
        code_by_status = {
            404: "NOT_FOUND",
            405: "METHOD_NOT_ALLOWED",
        }
        message = (
            error.detail if isinstance(error.detail, str) else "Ошибка HTTP-запроса"
        )
        return JSONResponse(
            status_code=error.status_code,
            content=_error_body(
                code_by_status.get(error.status_code, "HTTP_ERROR"),
                message,
                _correlation_id(request),
            ),
            headers=error.headers,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(
        request: Request, error: Exception
    ) -> JSONResponse:
        correlation_id = _correlation_id(request)
        log.exception(
            "Необработанная ошибка: method=%s path=%s correlation_id=%s",
            request.method,
            request.url.path,
            correlation_id,
        )
        return JSONResponse(
            status_code=500,
            content=_error_body(
                "INTERNAL_ERROR",
                "Внутренняя ошибка сервиса",
                correlation_id,
            ),
        )
