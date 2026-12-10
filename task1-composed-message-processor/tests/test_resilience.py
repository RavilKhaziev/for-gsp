from __future__ import annotations

import asyncio

import pytest

from app.resilience import (
    Bulkhead,
    BulkheadFullError,
    CircuitBreaker,
    CircuitOpenError,
    RetryPolicy,
)


def test_circuit_breaker_opens_on_failure_rate_in_window():
    breaker = CircuitBreaker(
        window_size=4,
        min_calls=4,
        failure_rate_threshold=0.5,
        open_seconds=10,
        half_open_max_calls=1,
    )

    for _ in range(2):
        breaker.before_call()
        breaker.record_success()
    for _ in range(2):
        breaker.before_call()
        breaker.record_failure()

    snapshot = breaker.snapshot()
    assert snapshot["state"] == "OPEN"
    assert snapshot["calls_in_window"] == 4
    assert snapshot["failure_rate"] == 0.5


def test_circuit_breaker_half_open_allows_only_one_probe():
    now = [0.0]

    breaker = CircuitBreaker(
        window_size=2,
        min_calls=2,
        failure_rate_threshold=1.0,
        open_seconds=10,
        half_open_max_calls=1,
        clock=lambda: now[0],
    )

    for _ in range(2):
        breaker.before_call()
        breaker.record_failure()
    assert breaker.state.value == "OPEN"

    with pytest.raises(CircuitOpenError):
        breaker.before_call()

    now[0] = 10.0
    breaker.before_call()
    assert breaker.state.value == "HALF_OPEN"

    with pytest.raises(CircuitOpenError):
        breaker.before_call()

    breaker.record_success()
    assert breaker.state.value == "CLOSED"


async def test_bulkhead_rejects_when_all_slots_are_busy():
    bulkhead = Bulkhead(max_concurrent=1, acquire_timeout_seconds=0.01)
    entered = asyncio.Event()
    release = asyncio.Event()

    async def hold_slot() -> None:
        async with bulkhead.slot():
            entered.set()
            await release.wait()

    task = asyncio.create_task(hold_slot())
    await asyncio.wait_for(entered.wait(), timeout=0.5)

    with pytest.raises(BulkheadFullError):
        async with bulkhead.slot():
            pass

    assert bulkhead.snapshot()["rejected_total"] == 1
    release.set()
    await task


def test_retry_policy_uses_exponential_backoff_with_jitter_bounds():
    policy = RetryPolicy(
        max_attempts=3,
        base_delay_seconds=0.1,
        max_delay_seconds=0.4,
    )

    first = policy.delay_seconds(1)
    second = policy.delay_seconds(2)
    third = policy.delay_seconds(3)
    far = policy.delay_seconds(10)

    assert 0.05 <= first <= 0.1
    assert 0.1 <= second <= 0.2
    assert 0.2 <= third <= 0.4
    assert 0 <= far <= 0.4
