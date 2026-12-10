from __future__ import annotations

from dataclasses import replace

import httpx
import pytest
from fastapi import FastAPI

from app.config import Settings
from app.main import create_app


@pytest.fixture
def base_settings() -> Settings:
    return Settings(
        warehouse_base_url="http://warehouse.test",
        warehouse_total_timeout=0.6,
        warehouse_attempt_timeout=0.1,
        warehouse_max_attempts=3,
        warehouse_retry_base_delay=0.001,
        warehouse_retry_max_delay=0.002,
        warehouse_circuit_window=4,
        warehouse_circuit_min_calls=4,
        warehouse_circuit_failure_rate=0.5,
        warehouse_circuit_open_seconds=0.05,
        warehouse_circuit_half_open_max_calls=1,
        warehouse_bulkhead_max_concurrent=4,
        warehouse_bulkhead_acquire_timeout=0.01,
        http_connect_timeout=0.05,
        log_level="WARNING",
    )


@pytest.fixture
def make_app(base_settings: Settings):
    def factory(
        handler,
        **overrides,
    ) -> FastAPI:
        settings = replace(base_settings, **overrides)
        return create_app(
            settings,
            warehouse_transport=httpx.MockTransport(handler),
        )

    return factory
