"""Имитатор внешнего склада для локальной демонстрации.

Это не часть решения и не замена реальному складу: сервис заявок
обращается к складу по адресу из WAREHOUSE_BASE_URL. Имитатор нужен,
чтобы можно было воспроизвести медленный ответ, 503 и 404 без отдельной
инфраструктуры.

Сценарии по артикулу:
  P-42   — достаточно (100 шт.);
  P-17   — 10 шт.;
  P-43   — 2 шт.;
  P-SLOW — отвечает через 10 секунд;
  P-DOWN — всегда 503;
  P-BAD  — всегда 400;
  P-404  — всегда 404;
  прочие — 404.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections import Counter

from fastapi import FastAPI, HTTPException, Query

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s | %(message)s"
)
log = logging.getLogger("warehouse-stub")

app = FastAPI(title="Warehouse stub", version="1.0.0")

STOCK = {
    "P-42": 100,
    "P-17": 10,
    "P-43": 2,
    "P-SLOW": 100,
}
DEFAULT_LATENCY_MS = int(os.getenv("STUB_LATENCY_MS", "150"))
CALLS: Counter[str] = Counter()


@app.get("/v1/parts/{sku}/availability")
async def availability(
    sku: str,
    quantity: int = Query(..., ge=1),
) -> dict[str, object]:
    CALLS[sku] += 1
    log.info("Запрос наличия: sku=%s quantity=%d", sku, quantity)

    if sku == "P-SLOW":
        await asyncio.sleep(10)
    elif sku == "P-DOWN":
        raise HTTPException(status_code=503, detail="Склад временно недоступен")
    elif sku == "P-BAD":
        raise HTTPException(status_code=400, detail="Некорректный артикул")
    elif sku == "P-404" or sku not in STOCK:
        raise HTTPException(status_code=404, detail=f"Артикул {sku} не найден")

    if DEFAULT_LATENCY_MS > 0:
        await asyncio.sleep(DEFAULT_LATENCY_MS / 1000)

    return {
        "sku": sku,
        "quantity": quantity,
        "available": STOCK[sku] >= quantity,
    }


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/_stub/stats")
async def stats() -> dict[str, object]:
    return {"calls": dict(CALLS)}


@app.post("/_stub/reset")
async def reset() -> dict[str, str]:
    CALLS.clear()
    return {"status": "reset"}
