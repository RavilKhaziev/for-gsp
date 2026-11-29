# Практика 1. Точка-точка и публикация-подписка

Задачи разделены на независимые подпапки. В каждой свой `docker-compose.yml`, приложения и RabbitMQ.

- `task1-point-to-point` — заявки на ремонт скважин, одна заявка достаётся ровно одной бригаде.
- `task2-pub-sub` — изменение цены на баррель, независимые копии для трёх отделов.

Запускать нужно по одной задаче:

```bash
cd task1-point-to-point
docker compose up --build
```

или:

```bash
cd task2-pub-sub
docker compose up --build
```

Порты по умолчанию: `task1-point-to-point` — 5673/15673, `task2-pub-sub` — 5674/15674.
RabbitMQ UI: http://localhost:15673 и http://localhost:15674 (guest / guest).
При необходимости порты можно переопределить: `RABBITMQ_PORT` и `RABBITMQ_UI_PORT`.
