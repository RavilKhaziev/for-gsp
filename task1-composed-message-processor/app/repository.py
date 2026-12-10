from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from app.models import Well, WorkOrder


class InMemoryWorkOrderRepository:
    """Хранилище заявок в памяти.

    В задании достаточно одной заранее подготовленной заявки. После
    инициализации словарь не меняется, поэтому чтение по номеру не требует
    блокировок и не обращается к внешним системам.
    """

    def __init__(self, orders: Iterable[WorkOrder]) -> None:
        self._orders = {order.number: order for order in orders}
        if not self._orders:
            raise ValueError("Нужна хотя бы одна заявка")

    def get(self, number: str) -> WorkOrder | None:
        return self._orders.get(number)

    @classmethod
    def with_demo_order(cls) -> InMemoryWorkOrderRepository:
        order = WorkOrder(
            number="42",
            status="IN_PROGRESS",
            priority="HIGH",
            description="Утечка в фонтанной арматуре, требуется ремонт бригадой ТКРС",
            well=Well(
                id="W-17",
                name="Скважина № 17",
                field="Приобское",
            ),
            assigned_crew="Бригада № 8",
            created_at=datetime(2026, 12, 5, 8, 15, tzinfo=UTC),
            planned_at=datetime(2026, 12, 5, 14, 0, tzinfo=UTC),
        )
        return cls([order])
