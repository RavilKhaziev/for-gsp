# Задание 1. Точка-точка

Диспетчер отправляет заявки в очередь `repair.requests`. Три бригады читают одну очередь, поэтому каждая заявка достаётся ровно одной бригаде.

Паттерны:

- Point-to-Point Channel / Work Queue — заявка выполняется одной бригадой.
- Competing Consumers — бригады параллельно разбирают одну очередь.
- Idempotent Receiver — повторно доставленная заявка не выполняется дважды.

## Запуск

```bash
docker compose up --build
```

Логи:

```bash
docker compose logs -f dispatcher crew-1 crew-2 crew-3
```

RabbitMQ UI: http://localhost:15673 (guest / guest).

Остановка:

```bash
docker compose down -v
```
