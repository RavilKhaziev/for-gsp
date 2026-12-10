from __future__ import annotations

import asyncio
import time

import httpx

from tests.helpers import started_client


async def test_circuit_breaker_opens_and_recovers_after_half_open_probe(make_app):
    calls = 0
    fail = True

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if fail:
            return httpx.Response(503, json={"message": "down"})
        return httpx.Response(
            200,
            json={"sku": "P-42", "quantity": 3, "available": True},
        )

    app = make_app(
        handler,
        warehouse_total_timeout=0.3,
        warehouse_attempt_timeout=0.05,
        warehouse_max_attempts=1,
        warehouse_circuit_window=2,
        warehouse_circuit_min_calls=2,
        warehouse_circuit_failure_rate=1.0,
        warehouse_circuit_open_seconds=0.2,
    )

    async with started_client(app) as (client, app):
        first = await client.get("/v1/parts/P-42/availability?quantity=3")
        second = await client.get("/v1/parts/P-42/availability?quantity=3")
        assert first.json()["reason"] == "WAREHOUSE_UNAVAILABLE"
        assert second.json()["reason"] == "WAREHOUSE_UNAVAILABLE"
        assert calls == 2
        assert app.state.warehouse_breaker.snapshot()["state"] == "OPEN"

        third = await client.get("/v1/parts/P-42/availability?quantity=3")
        body = third.json()
        assert body["status"] == "UNKNOWN"
        assert body["reason"] == "CIRCUIT_OPEN"
        assert body["attempts"] == 0
        assert body["retry_after_seconds"] >= 1.0
        assert calls == 2, "при разомкнутой цепи склад не должен вызываться"

        fail = False
        await asyncio.sleep(0.25)
        fourth = await client.get("/v1/parts/P-42/availability?quantity=3")

        assert fourth.json()["status"] == "AVAILABLE"
        assert calls == 3
        assert app.state.warehouse_breaker.snapshot()["state"] == "CLOSED"


async def test_bulkhead_rejects_excess_calls_but_order_read_stays_fast(make_app):
    entered = asyncio.Event()
    release = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        entered.set()
        await release.wait()
        return httpx.Response(
            200,
            json={"sku": "P-42", "quantity": 3, "available": True},
        )

    app = make_app(
        handler,
        warehouse_total_timeout=1.0,
        warehouse_attempt_timeout=0.5,
        warehouse_max_attempts=1,
        warehouse_bulkhead_max_concurrent=1,
        warehouse_bulkhead_acquire_timeout=0.02,
        warehouse_circuit_window=10,
        warehouse_circuit_min_calls=10,
    )

    async with started_client(app) as (client, app):
        first_task = asyncio.create_task(
            client.get("/v1/parts/P-42/availability?quantity=3")
        )
        await asyncio.wait_for(entered.wait(), timeout=0.5)

        started = time.perf_counter()
        second = await client.get("/v1/parts/P-42/availability?quantity=3")
        second_elapsed = time.perf_counter() - started

        assert second.json()["status"] == "UNKNOWN"
        assert second.json()["reason"] == "BUSY"
        assert second_elapsed < 0.3

        started = time.perf_counter()
        order = await client.get("/v1/work-orders/42")
        order_elapsed = time.perf_counter() - started
        assert order.status_code == 200
        assert order_elapsed < 0.1

        release.set()
        first = await first_task
        assert first.json()["status"] == "AVAILABLE"
        assert app.state.warehouse_bulkhead.snapshot()["rejected_total"] == 1


async def test_order_read_is_fast_while_many_warehouse_calls_are_waiting(make_app):
    entered = 0
    all_entered = asyncio.Event()
    release = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal entered
        entered += 1
        if entered == 10:
            all_entered.set()
        await release.wait()
        return httpx.Response(
            200,
            json={"sku": "P-42", "quantity": 3, "available": True},
        )

    app = make_app(
        handler,
        warehouse_total_timeout=2.0,
        warehouse_attempt_timeout=1.0,
        warehouse_max_attempts=1,
        warehouse_bulkhead_max_concurrent=20,
        warehouse_circuit_window=10,
        warehouse_circuit_min_calls=10,
    )

    async with started_client(app) as (client, _):
        tasks = [
            asyncio.create_task(client.get("/v1/parts/P-42/availability?quantity=3"))
            for _ in range(10)
        ]
        await asyncio.wait_for(all_entered.wait(), timeout=1.0)

        started = time.perf_counter()
        order = await client.get("/v1/work-orders/42")
        order_elapsed = time.perf_counter() - started

        assert order.status_code == 200
        assert order.json()["number"] == "42"
        assert order_elapsed < 0.1, (
            "просмотр заявки не должен ждать, пока склад отвечает"
        )

        release.set()
        responses = await asyncio.gather(*tasks)
        assert all(response.status_code == 200 for response in responses)
        assert all(response.json()["status"] == "AVAILABLE" for response in responses)


async def test_work_order_read_does_not_touch_warehouse(make_app):
    async def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("склад не должен вызываться при просмотре заявки")

    async with started_client(make_app(handler)) as (client, _):
        found = await client.get("/v1/work-orders/42")
        missing = await client.get("/v1/work-orders/999")

    assert found.status_code == 200
    body = found.json()
    assert body["number"] == "42"
    assert body["well"]["name"] == "Скважина № 17"
    assert body["assigned_crew"] == "Бригада № 8"

    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "WORK_ORDER_NOT_FOUND"


async def test_readiness_stays_ready_when_warehouse_circuit_opens(make_app):
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"message": "down"})

    app = make_app(
        handler,
        warehouse_max_attempts=1,
        warehouse_circuit_window=1,
        warehouse_circuit_min_calls=1,
        warehouse_circuit_failure_rate=1.0,
    )

    async with started_client(app) as (client, _):
        await client.get("/v1/parts/P-42/availability?quantity=3")
        live = await client.get("/health/live")
        ready = await client.get("/health/ready")
        order = await client.get("/v1/work-orders/42")

    assert live.status_code == 200
    assert ready.status_code == 200
    assert ready.json()["checks"]["warehouse"] == "OPEN"
    assert order.status_code == 200
