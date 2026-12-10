from __future__ import annotations

import asyncio
import logging
import random
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import StrEnum

log = logging.getLogger(__name__)


class BulkheadFullError(Exception):
    """Все слоты Bulkhead заняты, ждать дольше нельзя."""

    def __init__(self, acquire_timeout_seconds: float) -> None:
        super().__init__(
            f"Нет свободного слота Bulkhead за {acquire_timeout_seconds:.3f} с"
        )
        self.acquire_timeout_seconds = acquire_timeout_seconds


class CircuitOpenError(Exception):
    """Circuit Breaker разомкнут, вызов к зависимости не отправлялся."""

    def __init__(self, retry_after_seconds: float) -> None:
        super().__init__("Circuit Breaker разомкнут")
        self.retry_after_seconds = retry_after_seconds


class CircuitState(StrEnum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class CircuitBreaker:
    """Circuit Breaker со скользящим окном исходов.

    Рассчитан на один event loop и один процесс: методы меняют состояние
    синхронно, без await, поэтому отдельная блокировка не нужна.
    """

    def __init__(
        self,
        window_size: int,
        min_calls: int,
        failure_rate_threshold: float,
        open_seconds: float,
        half_open_max_calls: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._window_size = window_size
        self._min_calls = min_calls
        self._failure_rate_threshold = failure_rate_threshold
        self._open_seconds = open_seconds
        self._half_open_max_calls = half_open_max_calls
        self._clock = clock

        self._state = CircuitState.CLOSED
        self._events: deque[bool] = deque(maxlen=window_size)
        self._opened_at: float | None = None
        self._half_open_in_flight = 0

    @property
    def state(self) -> CircuitState:
        return self._state

    def before_call(self) -> None:
        """Проверяет, можно ли сделать вызов, и занимает пробный слот."""
        if self._state is CircuitState.OPEN:
            opened_at = (
                self._opened_at if self._opened_at is not None else self._clock()
            )
            elapsed = self._clock() - opened_at
            if elapsed >= self._open_seconds:
                self._transition(CircuitState.HALF_OPEN)
                self._half_open_in_flight = 0
            else:
                raise CircuitOpenError(self._remaining_open_seconds())

        if self._state is CircuitState.HALF_OPEN:
            if self._half_open_in_flight >= self._half_open_max_calls:
                raise CircuitOpenError(0.0)
            self._half_open_in_flight += 1

    def record_success(self) -> None:
        if self._state is CircuitState.HALF_OPEN:
            self._half_open_in_flight = max(0, self._half_open_in_flight - 1)
            self._events.clear()
            self._opened_at = None
            self._transition(CircuitState.CLOSED)
            return

        # Успех старого вызова, пришедший уже после размыкания,
        # не должен преждевременно закрывать цепь.
        if self._state is CircuitState.CLOSED:
            self._events.append(False)

    def record_failure(self) -> None:
        if self._state is CircuitState.HALF_OPEN:
            self._half_open_in_flight = max(0, self._half_open_in_flight - 1)
            self._events.append(True)
            self._open()
            return

        if self._state is CircuitState.CLOSED:
            self._events.append(True)
            if len(self._events) < self._min_calls:
                return
            failures = sum(self._events)
            failure_rate = failures / len(self._events)
            if failure_rate >= self._failure_rate_threshold:
                self._open()

    def snapshot(self) -> dict[str, object]:
        calls = len(self._events)
        failures = sum(self._events)
        return {
            "state": self._state.value,
            "window_size": self._window_size,
            "min_calls": self._min_calls,
            "failure_rate_threshold": self._failure_rate_threshold,
            "open_seconds": self._open_seconds,
            "half_open_max_calls": self._half_open_max_calls,
            "calls_in_window": calls,
            "failures_in_window": failures,
            "failure_rate": round(failures / calls, 3) if calls else 0.0,
            "open_remaining_seconds": round(self._remaining_open_seconds(), 3),
            "half_open_in_flight": self._half_open_in_flight,
        }

    def _open(self) -> None:
        if self._state is CircuitState.OPEN:
            return
        self._opened_at = self._clock()
        self._half_open_in_flight = 0
        self._transition(CircuitState.OPEN)

    def _remaining_open_seconds(self) -> float:
        if self._state is not CircuitState.OPEN or self._opened_at is None:
            return 0.0
        return max(0.0, self._open_seconds - (self._clock() - self._opened_at))

    def _transition(self, new_state: CircuitState) -> None:
        old_state = self._state
        if old_state is new_state:
            return
        self._state = new_state
        level = logging.WARNING if new_state is CircuitState.OPEN else logging.INFO
        log.log(
            level,
            "Circuit Breaker: %s -> %s (окно: %s, минимум: %s, порог: %.2f)",
            old_state.value,
            new_state.value,
            self._window_size,
            self._min_calls,
            self._failure_rate_threshold,
        )


class Bulkhead:
    """Ограничивает число одновременных обращений к складу.

    Слот удерживается на всё логическое обращение, включая повторы и паузы
    между ними: так проще посчитать, сколько ресурсов занимает зависимость.
    """

    def __init__(
        self,
        max_concurrent: int,
        acquire_timeout_seconds: float,
    ) -> None:
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._max_concurrent = max_concurrent
        self._acquire_timeout_seconds = acquire_timeout_seconds
        self._in_flight = 0
        self._rejected = 0

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[None]:
        try:
            async with asyncio.timeout(self._acquire_timeout_seconds):
                await self._semaphore.acquire()
        except TimeoutError as error:
            self._rejected += 1
            raise BulkheadFullError(self._acquire_timeout_seconds) from error

        self._in_flight += 1
        try:
            yield
        finally:
            self._in_flight -= 1
            self._semaphore.release()

    def snapshot(self) -> dict[str, object]:
        return {
            "max_concurrent": self._max_concurrent,
            "acquire_timeout_seconds": self._acquire_timeout_seconds,
            "in_flight": self._in_flight,
            "available_slots": max(0, self._max_concurrent - self._in_flight),
            "rejected_total": self._rejected,
        }


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Расписание пауз между повторами: экспонента с jitter."""

    max_attempts: int
    base_delay_seconds: float
    max_delay_seconds: float
    jitter_ratio: float = 0.5

    def delay_seconds(self, attempt: int) -> float:
        exponential = self.base_delay_seconds * (2 ** (attempt - 1))
        cap = min(self.max_delay_seconds, exponential)
        low = cap * (1 - self.jitter_ratio)
        return random.uniform(low, cap)
