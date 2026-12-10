from __future__ import annotations

import os
from dataclasses import dataclass


def _env_str(name: str, default: str) -> str:
    value = os.getenv(name, default).strip()
    if not value:
        raise ValueError(f"{name} не может быть пустым")
    return value


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError as error:
        raise ValueError(
            f"{name} должен быть целым числом, получено {raw!r}"
        ) from error


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError as error:
        raise ValueError(f"{name} должен быть числом, получено {raw!r}") from error


@dataclass(frozen=True, slots=True)
class Settings:
    """Настройки сервиса заявок и клиента внешнего склада.

    Все параметры вынесены в переменные окружения, чтобы бюджет ожидания
    и пороги отказоустойчивости можно было менять без пересборки образа.
    """

    warehouse_base_url: str = "http://localhost:8081"

    # Общий бюджет ожидания ответа склада для одной операции проверки.
    warehouse_total_timeout: float = 2.5
    # Ограничение на одну HTTP-попытку внутри общего бюджета.
    warehouse_attempt_timeout: float = 0.7
    warehouse_max_attempts: int = 3

    # Пауза перед повтором: экспонента с разбросом, чтобы клиенты
    # не повторяли запросы одновременно.
    warehouse_retry_base_delay: float = 0.1
    warehouse_retry_max_delay: float = 0.4

    # Circuit Breaker: скользящее окно исходов обращений к складу.
    warehouse_circuit_window: int = 10
    warehouse_circuit_min_calls: int = 10
    warehouse_circuit_failure_rate: float = 0.5
    warehouse_circuit_open_seconds: float = 10.0
    warehouse_circuit_half_open_max_calls: int = 1

    # Bulkhead: сколько обращений к складу может выполняться одновременно.
    warehouse_bulkhead_max_concurrent: int = 20
    warehouse_bulkhead_acquire_timeout: float = 0.1

    # Таймаут установки TCP-соединения. Он меньше таймаута попытки,
    # чтобы отличить «склад недоступен» от «склад думает слишком долго».
    http_connect_timeout: float = 0.5

    log_level: str = "INFO"

    def __post_init__(self) -> None:
        if not self.warehouse_base_url.startswith(("http://", "https://")):
            raise ValueError(
                "WAREHOUSE_BASE_URL должен начинаться с http:// или https://"
            )
        if self.warehouse_total_timeout <= 0:
            raise ValueError("WAREHOUSE_TOTAL_TIMEOUT_SECONDS должен быть больше 0")
        if self.warehouse_attempt_timeout <= 0:
            raise ValueError("WAREHOUSE_ATTEMPT_TIMEOUT_SECONDS должен быть больше 0")
        if self.warehouse_attempt_timeout > self.warehouse_total_timeout:
            raise ValueError(
                "Таймаут попытки не может превышать общий бюджет ожидания склада"
            )
        if self.warehouse_max_attempts < 1:
            raise ValueError("WAREHOUSE_MAX_ATTEMPTS должен быть не меньше 1")
        if self.warehouse_retry_base_delay < 0 or self.warehouse_retry_max_delay < 0:
            raise ValueError("Задержки повторов не могут быть отрицательными")
        if self.warehouse_retry_max_delay < self.warehouse_retry_base_delay:
            raise ValueError("Максимальная задержка повтора меньше базовой")
        if self.warehouse_circuit_window < 1:
            raise ValueError("Окно Circuit Breaker должно быть не меньше 1")
        if not 1 <= self.warehouse_circuit_min_calls <= self.warehouse_circuit_window:
            raise ValueError(
                "Порог минимума вызовов должен попадать в окно Circuit Breaker"
            )
        if not 0 < self.warehouse_circuit_failure_rate <= 1:
            raise ValueError("Порог доли ошибок должен быть в диапазоне (0, 1]")
        if self.warehouse_circuit_open_seconds <= 0:
            raise ValueError("Пауза Circuit Breaker должна быть больше 0")
        if self.warehouse_circuit_half_open_max_calls < 1:
            raise ValueError("Число пробных вызовов должно быть не меньше 1")
        if self.warehouse_bulkhead_max_concurrent < 1:
            raise ValueError("Размер Bulkhead должен быть не меньше 1")
        if self.warehouse_bulkhead_acquire_timeout < 0:
            raise ValueError("Ожидание слота Bulkhead не может быть отрицательным")
        if self.http_connect_timeout <= 0:
            raise ValueError("HTTP_CONNECT_TIMEOUT_SECONDS должен быть больше 0")

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            warehouse_base_url=_env_str(
                "WAREHOUSE_BASE_URL", "http://localhost:8081"
            ).rstrip("/"),
            warehouse_total_timeout=_env_float("WAREHOUSE_TOTAL_TIMEOUT_SECONDS", 2.5),
            warehouse_attempt_timeout=_env_float(
                "WAREHOUSE_ATTEMPT_TIMEOUT_SECONDS", 0.7
            ),
            warehouse_max_attempts=_env_int("WAREHOUSE_MAX_ATTEMPTS", 3),
            warehouse_retry_base_delay=_env_float(
                "WAREHOUSE_RETRY_BASE_DELAY_SECONDS", 0.1
            ),
            warehouse_retry_max_delay=_env_float(
                "WAREHOUSE_RETRY_MAX_DELAY_SECONDS", 0.4
            ),
            warehouse_circuit_window=_env_int("WAREHOUSE_CIRCUIT_WINDOW", 10),
            warehouse_circuit_min_calls=_env_int("WAREHOUSE_CIRCUIT_MIN_CALLS", 10),
            warehouse_circuit_failure_rate=_env_float(
                "WAREHOUSE_CIRCUIT_FAILURE_RATE", 0.5
            ),
            warehouse_circuit_open_seconds=_env_float(
                "WAREHOUSE_CIRCUIT_OPEN_SECONDS", 10.0
            ),
            warehouse_circuit_half_open_max_calls=_env_int(
                "WAREHOUSE_CIRCUIT_HALF_OPEN_MAX_CALLS", 1
            ),
            warehouse_bulkhead_max_concurrent=_env_int(
                "WAREHOUSE_BULKHEAD_MAX_CONCURRENT", 20
            ),
            warehouse_bulkhead_acquire_timeout=_env_float(
                "WAREHOUSE_BULKHEAD_ACQUIRE_TIMEOUT_SECONDS", 0.1
            ),
            http_connect_timeout=_env_float("HTTP_CONNECT_TIMEOUT_SECONDS", 0.5),
            log_level=_env_str("LOG_LEVEL", "INFO").upper(),
        )
