# Практика 2. Составной обработчик сообщений

Задача вынесена в отдельную подпапку со своим `docker-compose.yml`:

- `task1-composed-message-processor` — комплексный ремонт скважины: Splitter + Router + Aggregator.

Запуск:

```bash
cd task1-composed-message-processor
docker compose up --build
```

RabbitMQ UI: http://localhost:15675 (guest / guest). Порты по умолчанию — 5675/15675.
При необходимости их можно переопределить: `RABBITMQ_PORT` и `RABBITMQ_UI_PORT`.
