from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.api import router
from app.config import Settings
from app.errors import install_exception_handlers
from app.metrics import Metrics
from app.observability import RequestContextMiddleware, configure_logging
from app.repository import InMemoryWorkOrderRepository
from app.resilience import Bulkhead, CircuitBreaker, RetryPolicy
from app.service import PartsAvailabilityService
from app.warehouse import WarehouseClient

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    configure_logging(settings.log_level)

    http = httpx.AsyncClient(
        timeout=httpx.Timeout(
            settings.warehouse_attempt_timeout,
            connect=settings.http_connect_timeout,
        ),
        limits=httpx.Limits(
            max_connections=settings.warehouse_bulkhead_max_concurrent,
            max_keepalive_connections=max(
                1, settings.warehouse_bulkhead_max_concurrent // 2
            ),
        ),
        transport=app.state.warehouse_transport,
    )

    breaker = CircuitBreaker(
        window_size=settings.warehouse_circuit_window,
        min_calls=settings.warehouse_circuit_min_calls,
        failure_rate_threshold=settings.warehouse_circuit_failure_rate,
        open_seconds=settings.warehouse_circuit_open_seconds,
        half_open_max_calls=settings.warehouse_circuit_half_open_max_calls,
    )
    bulkhead = Bulkhead(
        max_concurrent=settings.warehouse_bulkhead_max_concurrent,
        acquire_timeout_seconds=settings.warehouse_bulkhead_acquire_timeout,
    )
    retry = RetryPolicy(
        max_attempts=settings.warehouse_max_attempts,
        base_delay_seconds=settings.warehouse_retry_base_delay,
        max_delay_seconds=settings.warehouse_retry_max_delay,
    )

    app.state.warehouse_breaker = breaker
    app.state.warehouse_bulkhead = bulkhead
    app.state.availability_service = PartsAvailabilityService(
        client=WarehouseClient(
            http,
            settings.warehouse_base_url,
            settings.http_connect_timeout,
        ),
        breaker=breaker,
        bulkhead=bulkhead,
        retry=retry,
        settings=settings,
        metrics=app.state.metrics,
    )

    log.info(
        "Сервис заявок запущен: warehouse=%s total_timeout=%.2fс attempts=%d "
        "circuit_open=%.1fс bulkhead=%d",
        settings.warehouse_base_url,
        settings.warehouse_total_timeout,
        settings.warehouse_max_attempts,
        settings.warehouse_circuit_open_seconds,
        settings.warehouse_bulkhead_max_concurrent,
    )
    try:
        yield
    finally:
        await http.aclose()
        log.info("Сервис заявок остановлен")


def create_app(
    settings: Settings | None = None,
    warehouse_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    app_settings = settings or Settings.from_env()

    app = FastAPI(
        title="Сервис заявок на ремонт скважин",
        version="1.0.0",
        description=(
            "Практика 3: защита сервиса заявок от медленного внешнего склада. "
            "Просмотр заявки по номеру не зависит от доступности склада."
        ),
        lifespan=lifespan,
    )
    app.state.settings = app_settings
    app.state.warehouse_transport = warehouse_transport
    app.state.metrics = Metrics()
    app.state.work_orders = InMemoryWorkOrderRepository.with_demo_order()

    # Middleware добавляет X-Request-ID и пишет строку запроса в лог.
    app.add_middleware(RequestContextMiddleware)
    install_exception_handlers(app)
    app.include_router(router)
    return app


app = create_app()
