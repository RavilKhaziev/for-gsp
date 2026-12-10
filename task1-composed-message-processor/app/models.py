from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class AvailabilityStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    NOT_AVAILABLE = "NOT_AVAILABLE"
    UNKNOWN = "UNKNOWN"


class AvailabilityReason(StrEnum):
    TIMEOUT = "TIMEOUT"
    WAREHOUSE_UNAVAILABLE = "WAREHOUSE_UNAVAILABLE"
    CIRCUIT_OPEN = "CIRCUIT_OPEN"
    BUSY = "BUSY"
    INVALID_RESPONSE = "INVALID_RESPONSE"


@dataclass(frozen=True, slots=True)
class WarehouseAvailability:
    """Успешный ответ склада по контракту warehouse.openapi.json."""

    sku: str
    quantity: int
    available: bool


@dataclass(frozen=True, slots=True)
class AvailabilityResult:
    """Результат проверки наличия, включая явное состояние «неизвестно»."""

    sku: str
    quantity: int
    status: AvailabilityStatus
    available: bool | None
    message: str
    reason: AvailabilityReason | None = None
    retryable: bool = False
    retry_after_seconds: float | None = None
    attempts: int = 0
    elapsed_ms: float = 0.0


@dataclass(frozen=True, slots=True)
class Well:
    id: str
    name: str
    field: str


@dataclass(frozen=True, slots=True)
class WorkOrder:
    number: str
    status: str
    priority: str
    description: str
    well: Well
    assigned_crew: str | None
    created_at: datetime
    planned_at: datetime | None


class WellResponse(BaseModel):
    id: str = Field(..., examples=["W-17"])
    name: str = Field(..., examples=["Скважина № 17"])
    field: str = Field(..., examples=["Приобское"])


class WorkOrderResponse(BaseModel):
    number: str = Field(..., examples=["42"])
    status: str = Field(..., examples=["IN_PROGRESS"])
    priority: str = Field(..., examples=["HIGH"])
    description: str = Field(
        ..., examples=["Утечка в фонтанной арматуре, требуется ремонт бригадой ТКРС"]
    )
    well: WellResponse
    assigned_crew: str | None = Field(None, examples=["Бригада № 8"])
    created_at: datetime
    planned_at: datetime | None

    @classmethod
    def from_domain(cls, order: WorkOrder) -> WorkOrderResponse:
        return cls(
            number=order.number,
            status=order.status,
            priority=order.priority,
            description=order.description,
            well=WellResponse(
                id=order.well.id,
                name=order.well.name,
                field=order.well.field,
            ),
            assigned_crew=order.assigned_crew,
            created_at=order.created_at,
            planned_at=order.planned_at,
        )


class AvailabilityResponse(BaseModel):
    sku: str = Field(..., examples=["P-42"])
    quantity: int = Field(..., ge=1, examples=[3])
    status: AvailabilityStatus
    available: bool | None = Field(
        None,
        description="true/false при успешном ответе склада, null если наличие неизвестно",
    )
    reason: AvailabilityReason | None = Field(
        None,
        description="Причина состояния UNKNOWN; для успешного ответа отсутствует",
    )
    message: str
    retryable: bool = Field(
        False,
        description="Можно ли безопасно повторить проверку позже",
    )
    retry_after_seconds: float | None = Field(
        None,
        description="Рекомендуемая пауза перед повтором, если известна",
    )
    attempts: int = Field(..., ge=0, description="Сколько HTTP-попыток сделал сервис")
    elapsed_ms: float = Field(..., ge=0, description="Сколько заняла проверка")
    correlation_id: str

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "sku": "P-42",
                    "quantity": 3,
                    "status": "AVAILABLE",
                    "available": True,
                    "reason": None,
                    "message": "Запчастей достаточно",
                    "retryable": False,
                    "retry_after_seconds": None,
                    "attempts": 1,
                    "elapsed_ms": 42.1,
                    "correlation_id": "6c1d6f0e8f4a4d6a9d5f2b2a0f3f1c7e",
                },
                {
                    "sku": "P-42",
                    "quantity": 3,
                    "status": "UNKNOWN",
                    "available": None,
                    "reason": "TIMEOUT",
                    "message": "Склад не ответил за 2.5 с. Наличие запчастей неизвестно.",
                    "retryable": True,
                    "retry_after_seconds": None,
                    "attempts": 3,
                    "elapsed_ms": 2504.3,
                    "correlation_id": "6c1d6f0e8f4a4d6a9d5f2b2a0f3f1c7e",
                },
            ]
        }
    )

    @classmethod
    def from_result(
        cls, result: AvailabilityResult, correlation_id: str
    ) -> AvailabilityResponse:
        return cls(
            sku=result.sku,
            quantity=result.quantity,
            status=result.status,
            available=result.available,
            reason=result.reason,
            message=result.message,
            retryable=result.retryable,
            retry_after_seconds=result.retry_after_seconds,
            attempts=result.attempts,
            elapsed_ms=result.elapsed_ms,
            correlation_id=correlation_id,
        )
