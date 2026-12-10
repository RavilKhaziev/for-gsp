from __future__ import annotations

import logging
from urllib.parse import quote

import httpx

from app.models import WarehouseAvailability

log = logging.getLogger(__name__)


class WarehouseError(Exception):
    """Базовая ошибка взаимодействия со складом."""


class WarehouseTimeoutError(WarehouseError):
    """Склад не ответил в отведённое время."""


class WarehouseUnavailableError(WarehouseError):
    """Временный сбой склада: сеть, 5xx или 429."""


class WarehouseBadRequestError(WarehouseError):
    """Склад отклонил запрос (400). Повторять бессмысленно."""


class SkuNotFoundError(WarehouseError):
    """Склад не знает такой артикул (404). Повторять бессмысленно."""


class WarehouseProtocolError(WarehouseError):
    """Склад ответил не по контракту."""


class WarehouseClient:
    """HTTP-клиент внешнего склада по контракту warehouse.openapi.json.

    Клиент намеренно не содержит политик повторов и предохранителей:
    он отвечает только за контракт и перевод HTTP-ответов в доменные ошибки.
    """

    def __init__(
        self,
        http: httpx.AsyncClient,
        base_url: str,
        connect_timeout_seconds: float,
    ) -> None:
        self._http = http
        self._base_url = base_url.rstrip("/")
        self._connect_timeout_seconds = connect_timeout_seconds

    async def check_availability(
        self,
        sku: str,
        quantity: int,
        correlation_id: str,
        timeout_seconds: float,
    ) -> WarehouseAvailability:
        url = f"{self._base_url}/v1/parts/{quote(sku, safe='')}/availability"
        headers = {
            "Accept": "application/json",
            "X-Request-ID": correlation_id,
        }
        request_timeout = httpx.Timeout(
            timeout_seconds,
            connect=min(self._connect_timeout_seconds, timeout_seconds),
        )

        try:
            response = await self._http.get(
                url,
                params={"quantity": quantity},
                headers=headers,
                timeout=request_timeout,
            )
        except httpx.TimeoutException as error:
            raise WarehouseTimeoutError(
                f"Склад не ответил за {timeout_seconds:.2f} с"
            ) from error
        except httpx.RequestError as error:
            raise WarehouseUnavailableError(
                f"Сетевая ошибка при обращении к складу: {error.__class__.__name__}"
            ) from error

        if response.status_code == 200:
            return self._parse_availability(response, sku, quantity)

        if response.status_code == 400:
            raise WarehouseBadRequestError(
                self._upstream_message(response, "Склад отклонил запрос")
            )
        if response.status_code == 404:
            raise SkuNotFoundError(
                self._upstream_message(response, f"Артикул {sku} не найден")
            )
        if response.status_code == 408:
            raise WarehouseTimeoutError(
                self._upstream_message(response, "Склад не успел обработать запрос")
            )
        if response.status_code == 429 or 500 <= response.status_code < 600:
            raise WarehouseUnavailableError(
                self._upstream_message(
                    response,
                    f"Склад временно недоступен (HTTP {response.status_code})",
                )
            )

        raise WarehouseProtocolError(
            f"Неожиданный HTTP-статус склада: {response.status_code}"
        )

    @staticmethod
    def _parse_availability(
        response: httpx.Response, sku: str, quantity: int
    ) -> WarehouseAvailability:
        try:
            payload = response.json()
        except ValueError as error:
            raise WarehouseProtocolError("Склад вернул не JSON") from error

        if not isinstance(payload, dict):
            raise WarehouseProtocolError("Ответ склада должен быть JSON-объектом")
        if payload.get("sku") != sku:
            raise WarehouseProtocolError(
                f"Склад вернул другой артикул: {payload.get('sku')!r}"
            )
        if payload.get("quantity") != quantity:
            raise WarehouseProtocolError(
                f"Склад вернул другое количество: {payload.get('quantity')!r}"
            )

        available = payload.get("available")
        if not isinstance(available, bool):
            raise WarehouseProtocolError("Поле available должно быть булевым значением")

        return WarehouseAvailability(
            sku=sku,
            quantity=quantity,
            available=available,
        )

    @staticmethod
    def _upstream_message(response: httpx.Response, fallback: str) -> str:
        try:
            payload = response.json()
        except ValueError:
            return fallback

        if isinstance(payload, dict):
            for key in ("message", "detail", "error"):
                value = payload.get(key)
                if isinstance(value, str) and value.strip():
                    return f"{fallback}: {value.strip()[:300]}"
        return fallback
