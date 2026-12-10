from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass

from app.config import Settings
from app.metrics import Metrics
from app.models import (
    AvailabilityReason,
    AvailabilityResult,
    AvailabilityStatus,
    WarehouseAvailability,
)
from app.resilience import (
    Bulkhead,
    BulkheadFullError,
    CircuitBreaker,
    CircuitOpenError,
    RetryPolicy,
)
from app.warehouse import (
    SkuNotFoundError,
    WarehouseBadRequestError,
    WarehouseClient,
    WarehouseProtocolError,
    WarehouseTimeoutError,
    WarehouseUnavailableError,
)

log = logging.getLogger(__name__)


@dataclass(slots=True)
class _CallProgress:
    attempts: int = 0


class PartsAvailabilityService:
    """Проверка наличия запчастей с защитой от медленного склада.

    Порядок защиты:
    1. общий deadline на всю операцию;
    2. Bulkhead ограничивает число одновременных обращений к складу;
    3. Circuit Breaker отсекает вызовы, пока склад «лежит»;
    4. Retry повторяет только временные сбои в пределах deadline;
    5. Timeout ограничивает каждую HTTP-попытку;
    6. любой неопределённый исход превращается в явный UNKNOWN.
    """

    def __init__(
        self,
        client: WarehouseClient,
        breaker: CircuitBreaker,
        bulkhead: Bulkhead,
        retry: RetryPolicy,
        settings: Settings,
        metrics: Metrics,
    ) -> None:
        self._client = client
        self._breaker = breaker
        self._bulkhead = bulkhead
        self._retry = retry
        self._settings = settings
        self._metrics = metrics

    async def check(
        self, sku: str, quantity: int, correlation_id: str
    ) -> AvailabilityResult:
        started = time.perf_counter()
        deadline = time.monotonic() + self._settings.warehouse_total_timeout
        progress = _CallProgress()

        try:
            async with asyncio.timeout(self._settings.warehouse_total_timeout):
                async with self._bulkhead.slot():
                    response = await self._call_with_retry(
                        sku=sku,
                        quantity=quantity,
                        correlation_id=correlation_id,
                        deadline=deadline,
                        progress=progress,
                    )
            result = self._success(
                response=response,
                progress=progress,
                started=started,
            )
        except BulkheadFullError:
            result = self._unknown(
                sku=sku,
                quantity=quantity,
                reason=AvailabilityReason.BUSY,
                message=(
                    "Слишком много одновременных проверок склада. "
                    "Наличие запчастей неизвестно; повторите через секунду."
                ),
                retryable=True,
                retry_after_seconds=1.0,
                progress=progress,
                started=started,
            )
        except CircuitOpenError as error:
            result = self._unknown(
                sku=sku,
                quantity=quantity,
                reason=AvailabilityReason.CIRCUIT_OPEN,
                message=(
                    "Обращения к складу временно приостановлены после серии сбоев. "
                    "Наличие запчастей неизвестно; повторите позже."
                ),
                retryable=True,
                retry_after_seconds=max(1.0, error.retry_after_seconds),
                progress=progress,
                started=started,
            )
        except (TimeoutError, WarehouseTimeoutError):
            result = self._unknown(
                sku=sku,
                quantity=quantity,
                reason=AvailabilityReason.TIMEOUT,
                message=(
                    f"Склад не ответил за {self._settings.warehouse_total_timeout:.1f} с. "
                    "Наличие запчастей неизвестно; повторите проверку позже."
                ),
                retryable=True,
                retry_after_seconds=None,
                progress=progress,
                started=started,
            )
        except WarehouseUnavailableError:
            result = self._unknown(
                sku=sku,
                quantity=quantity,
                reason=AvailabilityReason.WAREHOUSE_UNAVAILABLE,
                message=(
                    "Склад временно недоступен. "
                    "Наличие запчастей неизвестно; повторите проверку позже."
                ),
                retryable=True,
                retry_after_seconds=None,
                progress=progress,
                started=started,
            )
        except WarehouseProtocolError:
            result = self._unknown(
                sku=sku,
                quantity=quantity,
                reason=AvailabilityReason.INVALID_RESPONSE,
                message=(
                    "Склад вернул некорректный ответ. "
                    "Наличие запчастей неизвестно; требуется разбор."
                ),
                retryable=False,
                retry_after_seconds=None,
                progress=progress,
                started=started,
            )
        except (WarehouseBadRequestError, SkuNotFoundError):
            # Это не сбой склада, а ошибка в запросе или неизвестный артикул.
            # Пробрасываем наверх, чтобы API вернул 400/404, а не UNKNOWN.
            self._metrics.increment("availability", "CLIENT_ERROR")
            log.warning(
                "Проверка наличия отклонена: sku=%s quantity=%d correlation_id=%s",
                sku,
                quantity,
                correlation_id,
            )
            raise
        except Exception:
            self._metrics.increment("availability", "INTERNAL_ERROR")
            log.exception(
                "Внутренняя ошибка проверки наличия: sku=%s quantity=%d "
                "correlation_id=%s",
                sku,
                quantity,
                correlation_id,
            )
            raise

        outcome = result.status.value
        if result.reason is not None:
            outcome = f"{result.status.value}_{result.reason.value}"
        self._metrics.increment("availability", outcome)
        log.info(
            "Проверка наличия: sku=%s quantity=%d status=%s reason=%s "
            "attempts=%d elapsed_ms=%.1f circuit=%s bulkhead_in_flight=%d "
            "correlation_id=%s",
            result.sku,
            result.quantity,
            result.status.value,
            result.reason.value if result.reason else "-",
            result.attempts,
            result.elapsed_ms,
            self._breaker.state.value,
            self._bulkhead.snapshot()["in_flight"],
            correlation_id,
        )
        return result

    async def _call_with_retry(
        self,
        sku: str,
        quantity: int,
        correlation_id: str,
        deadline: float,
        progress: _CallProgress,
    ) -> WarehouseAvailability:
        last_error: WarehouseTimeoutError | WarehouseUnavailableError | None = None

        for attempt in range(1, self._retry.max_attempts + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise WarehouseTimeoutError("Общий бюджет ожидания склада исчерпан")

            try:
                return await self._attempt(
                    sku=sku,
                    quantity=quantity,
                    correlation_id=correlation_id,
                    timeout_seconds=min(
                        self._settings.warehouse_attempt_timeout, remaining
                    ),
                    progress=progress,
                )
            except (WarehouseTimeoutError, WarehouseUnavailableError) as error:
                last_error = error
                if attempt >= self._retry.max_attempts:
                    break

                delay = self._retry.delay_seconds(attempt)
                remaining = deadline - time.monotonic()
                if delay >= remaining:
                    break

                log.info(
                    "Повтор обращения к складу: attempt=%d/%d delay_ms=%.1f "
                    "причина=%s correlation_id=%s",
                    attempt + 1,
                    self._retry.max_attempts,
                    delay * 1000,
                    error.__class__.__name__,
                    correlation_id,
                )
                await asyncio.sleep(delay)

        if last_error is not None:
            raise last_error
        raise WarehouseTimeoutError("Общий бюджет ожидания склада исчерпан")

    async def _attempt(
        self,
        sku: str,
        quantity: int,
        correlation_id: str,
        timeout_seconds: float,
        progress: _CallProgress,
    ) -> WarehouseAvailability:
        self._breaker.before_call()
        progress.attempts += 1
        try:
            async with asyncio.timeout(timeout_seconds):
                response = await self._client.check_availability(
                    sku=sku,
                    quantity=quantity,
                    correlation_id=correlation_id,
                    timeout_seconds=timeout_seconds,
                )
        except asyncio.CancelledError:
            # Отмена сверху (общий deadline) — это тоже неуспешное обращение
            # к складу, и Circuit Breaker должен её учесть.
            self._breaker.record_failure()
            raise
        except TimeoutError as error:
            self._breaker.record_failure()
            raise WarehouseTimeoutError(
                f"Склад не ответил за {timeout_seconds:.2f} с"
            ) from error
        except WarehouseTimeoutError:
            self._breaker.record_failure()
            raise
        except WarehouseUnavailableError:
            self._breaker.record_failure()
            raise
        except WarehouseProtocolError:
            self._breaker.record_failure()
            raise
        except (WarehouseBadRequestError, SkuNotFoundError):
            # Склад ответил содержательно: он жив, просто запрос неверный.
            self._breaker.record_success()
            raise
        except Exception:
            self._breaker.record_failure()
            raise
        else:
            self._breaker.record_success()
            return response

    def _success(
        self,
        response: WarehouseAvailability,
        progress: _CallProgress,
        started: float,
    ) -> AvailabilityResult:
        if response.available:
            status = AvailabilityStatus.AVAILABLE
            message = "Запчастей достаточно"
        else:
            status = AvailabilityStatus.NOT_AVAILABLE
            message = "Запчастей недостаточно"

        return AvailabilityResult(
            sku=response.sku,
            quantity=response.quantity,
            status=status,
            available=response.available,
            message=message,
            retryable=False,
            attempts=progress.attempts,
            elapsed_ms=self._elapsed_ms(started),
        )

    def _unknown(
        self,
        sku: str,
        quantity: int,
        reason: AvailabilityReason,
        message: str,
        retryable: bool,
        retry_after_seconds: float | None,
        progress: _CallProgress,
        started: float,
    ) -> AvailabilityResult:
        return AvailabilityResult(
            sku=sku,
            quantity=quantity,
            status=AvailabilityStatus.UNKNOWN,
            available=None,
            message=message,
            reason=reason,
            retryable=retryable,
            retry_after_seconds=retry_after_seconds,
            attempts=progress.attempts,
            elapsed_ms=self._elapsed_ms(started),
        )

    @staticmethod
    def _elapsed_ms(started: float) -> float:
        return round((time.perf_counter() - started) * 1000, 1)
