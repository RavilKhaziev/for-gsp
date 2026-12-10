from __future__ import annotations

import logging
import re
import time
import uuid
from contextvars import ContextVar

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

correlation_id_var: ContextVar[str] = ContextVar("correlation_id", default="-")

REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
log = logging.getLogger("app.request")


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s | %(message)s",
        force=True,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)


class RequestContextMiddleware:
    """Присваивает correlation_id и добавляет его в ответ.

    Заголовок X-Request-ID принимается от клиента, если он безопасен,
    иначе генерируется новый. Один и тот же идентификатор уходит в склад,
    пишется в логи и возвращается клиенту.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        incoming = headers.get("x-request-id")
        correlation_id = (
            incoming
            if incoming and REQUEST_ID_PATTERN.fullmatch(incoming)
            else uuid.uuid4().hex
        )

        scope.setdefault("state", {})["correlation_id"] = correlation_id
        token = correlation_id_var.set(correlation_id)
        started = time.perf_counter()
        status_code = 500

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = correlation_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            duration_ms = (time.perf_counter() - started) * 1000
            path = scope.get("path", "")
            if not path.startswith("/health"):
                log.info(
                    "%s %s -> %s за %.1f мс correlation_id=%s",
                    scope.get("method", "-"),
                    path,
                    status_code,
                    duration_ms,
                    correlation_id,
                )
            correlation_id_var.reset(token)
