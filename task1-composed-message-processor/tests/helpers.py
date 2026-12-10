from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI


@asynccontextmanager
async def started_client(
    app: FastAPI,
) -> AsyncIterator[tuple[httpx.AsyncClient, FastAPI]]:
    """Запускает lifespan приложения и отдаёт ASGI-клиент."""
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            yield client, app
