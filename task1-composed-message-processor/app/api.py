from __future__ import annotations

from fastapi import APIRouter, Path, Query, Request, Response

from app.errors import ApiError
from app.models import AvailabilityResponse, WorkOrderResponse
from app.warehouse import SkuNotFoundError, WarehouseBadRequestError

router = APIRouter()


@router.get("/", include_in_schema=False)
async def root() -> dict[str, str]:
    return {
        "service": "work-orders",
        "docs": "/docs",
        "work_order": "/v1/work-orders/42",
        "availability": "/v1/parts/P-42/availability?quantity=3",
    }


@router.get(
    "/v1/work-orders/{number}",
    response_model=WorkOrderResponse,
    summary="Просмотреть заявку по номеру",
    description=(
        "Читает заранее подготовленную заявку из памяти. "
        "Операция не обращается к складу и не ждёт внешних сервисов."
    ),
)
async def get_work_order(
    request: Request,
    number: str = Path(..., min_length=1, max_length=64),
) -> WorkOrderResponse:
    order = request.app.state.work_orders.get(number)
    metrics = request.app.state.metrics

    if order is None:
        metrics.increment("work_order_read", "not_found")
        raise ApiError(
            404,
            "WORK_ORDER_NOT_FOUND",
            f"Заявка {number} не найдена",
        )

    metrics.increment("work_order_read", "found")
    return WorkOrderResponse.from_domain(order)


@router.get(
    "/v1/parts/{sku}/availability",
    response_model=AvailabilityResponse,
    summary="Проверить наличие запчастей на складе",
    description=(
        "Спрашивает внешний склад, хватает ли запчастей. Если склад отвечает "
        "слишком долго или недоступен, возвращает 200 со статусом UNKNOWN и "
        "понятной причиной: наличие в этом случае неизвестно, а не «нет»."
    ),
    responses={
        400: {"description": "Некорректный запрос"},
        404: {"description": "Артикул не найден на складе"},
    },
)
async def check_parts_availability(
    request: Request,
    response: Response,
    sku: str = Path(
        ...,
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$",
        examples=["P-42"],
    ),
    quantity: int = Query(
        ...,
        ge=1,
        le=1_000_000,
        description="Нужное количество запчастей",
        examples=[3],
    ),
) -> AvailabilityResponse:
    response.headers["Cache-Control"] = "no-store"
    correlation_id = request.state.correlation_id

    try:
        result = await request.app.state.availability_service.check(
            sku=sku,
            quantity=quantity,
            correlation_id=correlation_id,
        )
    except WarehouseBadRequestError as error:
        raise ApiError(
            400,
            "WAREHOUSE_BAD_REQUEST",
            f"Склад отклонил запрос: {error}",
        ) from error
    except SkuNotFoundError as error:
        raise ApiError(
            404,
            "SKU_NOT_FOUND",
            f"Артикул {sku} не найден на складе",
        ) from error

    return AvailabilityResponse.from_result(result, correlation_id)


@router.get("/health/live", include_in_schema=False)
async def liveness() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready", include_in_schema=False)
async def readiness(request: Request) -> dict[str, object]:
    # Готовность не завязана на доступность склада: иначе при сбое склада
    # все экземпляры сервиса заявок были бы исключены из балансировки,
    # и диспетчер потерял бы даже просмотр заявок. Состояние зависимости
    # отдаём справочно.
    return {
        "status": "ready",
        "checks": {
            "work_orders": "ok",
            "warehouse": request.app.state.warehouse_breaker.snapshot()["state"],
        },
    }


@router.get("/internal/warehouse/state", include_in_schema=False)
async def warehouse_state(request: Request) -> dict[str, object]:
    settings = request.app.state.settings
    return {
        "warehouse_base_url": settings.warehouse_base_url,
        "policy": {
            "total_timeout_seconds": settings.warehouse_total_timeout,
            "attempt_timeout_seconds": settings.warehouse_attempt_timeout,
            "max_attempts": settings.warehouse_max_attempts,
            "retry_base_delay_seconds": settings.warehouse_retry_base_delay,
            "retry_max_delay_seconds": settings.warehouse_retry_max_delay,
        },
        "circuit_breaker": request.app.state.warehouse_breaker.snapshot(),
        "bulkhead": request.app.state.warehouse_bulkhead.snapshot(),
        "metrics": request.app.state.metrics.snapshot(),
    }
