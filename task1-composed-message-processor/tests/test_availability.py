from __future__ import annotations

import asyncio
import time

import httpx

from tests.helpers import started_client


async def test_available_returns_200_and_passes_correlation_id(make_app):
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={"sku": "P-42", "quantity": 3, "available": True},
        )

    async with started_client(make_app(handler)) as (client, _):
        response = await client.get(
            "/v1/parts/P-42/availability?quantity=3",
            headers={"X-Request-ID": "cid-123"},
        )

    assert response.status_code == 200
    assert response.headers["x-request-id"] == "cid-123"
    body = response.json()
    assert body["status"] == "AVAILABLE"
    assert body["available"] is True
    assert body["reason"] is None
    assert body["attempts"] == 1
    assert body["correlation_id"] == "cid-123"

    assert len(seen) == 1
    assert seen[0].url.path == "/v1/parts/P-42/availability"
    assert seen[0].url.params["quantity"] == "3"
    assert seen[0].headers["x-request-id"] == "cid-123"


async def test_not_available_is_a_business_result_not_an_error(make_app):
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"sku": "P-43", "quantity": 5, "available": False},
        )

    async with started_client(make_app(handler)) as (client, _):
        response = await client.get("/v1/parts/P-43/availability?quantity=5")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "NOT_AVAILABLE"
    assert body["available"] is False
    assert body["retryable"] is False


async def test_unknown_sku_is_404_and_is_not_retried(make_app):
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(404, json={"message": "unknown sku"})

    async with started_client(make_app(handler)) as (client, _):
        response = await client.get("/v1/parts/P-404/availability?quantity=1")

    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "SKU_NOT_FOUND"
    assert len(seen) == 1


async def test_warehouse_bad_request_is_400_and_is_not_retried(make_app):
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(400, json={"message": "bad sku"})

    async with started_client(make_app(handler)) as (client, _):
        response = await client.get("/v1/parts/P-BAD/availability?quantity=1")

    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "WAREHOUSE_BAD_REQUEST"
    assert len(seen) == 1


async def test_503_is_retried_within_budget_then_returns_unknown(make_app):
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(503, json={"message": "maintenance"})

    app = make_app(
        handler,
        warehouse_total_timeout=0.5,
        warehouse_attempt_timeout=0.05,
        warehouse_max_attempts=3,
        warehouse_circuit_min_calls=4,
        warehouse_circuit_window=4,
    )
    async with started_client(app) as (client, _):
        response = await client.get("/v1/parts/P-42/availability?quantity=3")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "UNKNOWN"
    assert body["reason"] == "WAREHOUSE_UNAVAILABLE"
    assert body["available"] is None
    assert body["attempts"] == 3
    assert body["retryable"] is True
    assert len(seen) == 3


async def test_retry_succeeds_after_transient_503(make_app):
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, json={"message": "maintenance"})
        return httpx.Response(
            200,
            json={"sku": "P-42", "quantity": 3, "available": True},
        )

    app = make_app(
        handler,
        warehouse_total_timeout=0.5,
        warehouse_attempt_timeout=0.05,
        warehouse_max_attempts=3,
    )
    async with started_client(app) as (client, _):
        response = await client.get("/v1/parts/P-42/availability?quantity=3")

    body = response.json()
    assert body["status"] == "AVAILABLE"
    assert body["attempts"] == 2
    assert calls == 2


async def test_slow_warehouse_returns_unknown_timeout(make_app):
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(
            200,
            json={"sku": "P-42", "quantity": 3, "available": True},
        )

    app = make_app(
        handler,
        warehouse_total_timeout=0.4,
        warehouse_attempt_timeout=0.08,
        warehouse_max_attempts=3,
        warehouse_retry_base_delay=0.001,
        warehouse_retry_max_delay=0.002,
        warehouse_circuit_min_calls=10,
        warehouse_circuit_window=10,
    )
    started = time.perf_counter()
    async with started_client(app) as (client, _):
        response = await client.get("/v1/parts/P-42/availability?quantity=3")
    elapsed = time.perf_counter() - started

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "UNKNOWN"
    assert body["reason"] == "TIMEOUT"
    assert body["available"] is None
    assert body["retryable"] is True
    assert body["attempts"] == 3
    assert elapsed < 0.6


async def test_invalid_warehouse_payload_returns_unknown_without_retry(make_app):
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={"sku": "P-42", "quantity": 3, "available": "yes"},
        )

    async with started_client(make_app(handler)) as (client, _):
        response = await client.get("/v1/parts/P-42/availability?quantity=3")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "UNKNOWN"
    assert body["reason"] == "INVALID_RESPONSE"
    assert body["retryable"] is False
    assert len(seen) == 1


async def test_warehouse_returned_another_sku_is_invalid_response(make_app):
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={"sku": "P-99", "quantity": 3, "available": True},
        )

    async with started_client(make_app(handler)) as (client, _):
        response = await client.get("/v1/parts/P-42/availability?quantity=3")

    body = response.json()
    assert body["status"] == "UNKNOWN"
    assert body["reason"] == "INVALID_RESPONSE"
    assert len(seen) == 1


async def test_warehouse_non_json_response_is_invalid_response(make_app):
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>ok</html>")

    async with started_client(make_app(handler)) as (client, _):
        response = await client.get("/v1/parts/P-42/availability?quantity=3")

    body = response.json()
    assert body["status"] == "UNKNOWN"
    assert body["reason"] == "INVALID_RESPONSE"


async def test_network_error_is_retried_then_unknown(make_app):
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        raise httpx.ConnectError("connection refused", request=request)

    app = make_app(
        handler,
        warehouse_total_timeout=0.5,
        warehouse_attempt_timeout=0.05,
        warehouse_max_attempts=3,
        warehouse_circuit_min_calls=4,
        warehouse_circuit_window=4,
    )
    async with started_client(app) as (client, _):
        response = await client.get("/v1/parts/P-42/availability?quantity=3")

    body = response.json()
    assert body["status"] == "UNKNOWN"
    assert body["reason"] == "WAREHOUSE_UNAVAILABLE"
    assert body["attempts"] == 3
    assert len(seen) == 3


async def test_invalid_quantity_is_rejected_before_warehouse_call(make_app):
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    async with started_client(make_app(handler)) as (client, _):
        response = await client.get("/v1/parts/P-42/availability?quantity=0")

    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "INVALID_REQUEST"
    assert seen == []


async def test_correlation_id_is_generated_when_header_is_missing(make_app):
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={"sku": "P-42", "quantity": 3, "available": True},
        )

    async with started_client(make_app(handler)) as (client, _):
        response = await client.get("/v1/parts/P-42/availability?quantity=3")

    correlation_id = response.headers["x-request-id"]
    assert len(correlation_id) == 32
    assert response.json()["correlation_id"] == correlation_id
    assert seen[0].headers["x-request-id"] == correlation_id
