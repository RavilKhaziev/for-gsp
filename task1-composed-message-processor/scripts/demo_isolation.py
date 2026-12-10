"""Демонстрация изоляции просмотра заявки от медленного склада.

Запускает несколько одновременных проверок наличия по «медленному» артикулу
и в это время читает заявку по номеру. Показывает, что чтение заявки
не ждёт ответа склада.

Пример:
    python scripts/demo_isolation.py --base-url http://localhost:8080 --requests 10
"""

from __future__ import annotations

import argparse
import asyncio
import time

import httpx


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--requests", type=int, default=10)
    parser.add_argument("--sku", default="P-SLOW")
    parser.add_argument("--quantity", type=int, default=1)
    args = parser.parse_args()

    async with httpx.AsyncClient(base_url=args.base_url, timeout=15) as client:
        slow_tasks = [
            asyncio.create_task(
                client.get(
                    f"/v1/parts/{args.sku}/availability",
                    params={"quantity": args.quantity},
                )
            )
            for _ in range(args.requests)
        ]

        # Даём медленным проверкам уйти в склад и занять свои слоты.
        await asyncio.sleep(0.2)

        started = time.perf_counter()
        order = await client.get("/v1/work-orders/42")
        order_ms = (time.perf_counter() - started) * 1000

        print(f"GET /v1/work-orders/42 -> {order.status_code} за {order_ms:.1f} мс")
        print(f"Заявка: {order.json().get('number')} ({order.json().get('status')})")
        print(
            f"В этот момент выполнялось медленных проверок склада: "
            f"{sum(not task.done() for task in slow_tasks)}"
        )

        results = await asyncio.gather(*slow_tasks, return_exceptions=True)
        statuses = []
        for result in results:
            if isinstance(result, Exception):
                statuses.append(f"ошибка: {result.__class__.__name__}")
            else:
                body = result.json()
                statuses.append(f"{body.get('status')}/{body.get('reason')}")
        print(
            "Результаты проверок склада (после серии таймаутов цепь может разомкнуться):"
        )
        print(", ".join(statuses))


if __name__ == "__main__":
    asyncio.run(main())
