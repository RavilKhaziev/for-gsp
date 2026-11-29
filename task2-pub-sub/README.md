# Задание 2. Публикация-подписка

Трейдинг публикует изменение цены в fanout-exchange `price.news`. У Бухгалтерии, Нефтебазы и Аналитики свои очереди, привязанные к одному exchange. Каждый отдел получает свою копию сообщения.

Паттерны:

- Publish-Subscribe Channel — одна новость, независимые копии для всех отделов.
- Message Filter — Аналитика берёт только изменения от 1%.
- Idempotent Receiver — повторный `event_id` игнорируется.

## Запуск

```bash
docker compose up --build
```

Логи:

```bash
docker compose logs -f trader accounting oil-depot analytics
```

RabbitMQ UI: http://localhost:15674 (guest / guest).

Остановка:

```bash
docker compose down -v
```
