# Задание. Защита сервиса заявок от медленного склада

ФИО: **Хазиев Равиль Русланович**

Сервис заявок на ремонт скважин. Реализованы две операции:

- `GET /v1/work-orders/{number}` — просмотр заявки по номеру из памяти;
- `GET /v1/parts/{sku}/availability?quantity=N` — проверка наличия запчастей
  на внешнем складе.

Главное требование: пока склад отвечает медленно, просмотр заявки должен
оставаться доступным. Проверка наличия при этом не должна «подвешивать»
сервис: если наличие выяснить не удалось, пользователь получает явный
результат `UNKNOWN` с причиной, а не бесконечное ожидание и не ложное «нет».

## API

| Метод | Путь | Назначение |
|---|---|---|
| `GET` | `/v1/work-orders/42` | Заранее подготовленная заявка в памяти |
| `GET` | `/v1/parts/P-42/availability?quantity=3` | Проверка наличия на складе |
| `GET` | `/health/live` | Процесс жив |
| `GET` | `/health/ready` | Сервис готов принимать трафик |
| `GET` | `/internal/warehouse/state` | Состояние предохранителей и счётчики |

Успешная проверка возвращает `200` и один из статусов:

- `AVAILABLE` — запчастей достаточно;
- `NOT_AVAILABLE` — артикул известен, но запчастей не хватает;
- `UNKNOWN` — наличие неизвестно, причина в поле `reason`:
  `TIMEOUT`, `WAREHOUSE_UNAVAILABLE`, `CIRCUIT_OPEN`, `BUSY`,
  `INVALID_RESPONSE`.

`UNKNOWN` — это бизнес-результат проверки, поэтому он возвращается с `200`.
Ошибки запроса возвращаются как `400`/`404` в едином формате:

```json
{
  "error": {
    "code": "SKU_NOT_FOUND",
    "message": "Артикул P-404 не найден на складе",
    "retryable": false,
    "retry_after_seconds": null
  },
  "correlation_id": "..."
}
```

## Паттерны и где они в коде

| Паттерн | Что решает | Где реализован |
|---|---|---|
| Timeout | Склад не может держать запрос бесконечно | `app/service.py`, `app/warehouse.py` |
| Retry | Временный сбой склада можно пережить | `app/service.py`, `app/resilience.py` |
| Circuit Breaker | Серия сбоев не должна сжигать бюджет каждого запроса | `app/resilience.py`, `app/service.py` |
| Bulkhead | Медленный склад не занимает все ресурсы сервиса | `app/resilience.py`, `app/service.py` |
| Асинхронная изоляция | Просмотр заявки не ждёт склад | `app/main.py`, `app/warehouse.py` |
| Graceful Degradation | Вместо ошибки — понятный `UNKNOWN` с причиной | `app/models.py`, `app/service.py` |
| Health Check | Готовность не зависит от склада | `app/api.py` |
| Correlation ID | Один идентификатор в логах, ответе и запросе к складу | `app/observability.py` |

Подробное обоснование, сценарии и ограничения — в
[отчёте](../ОТЧЁТ.md).

## Бюджет ожидания

- Общий бюджет одной проверки: **2.5 с** — верхняя граница, которую ждёт
  пользователь.
- Одна HTTP-попытка: **0.7 с**.
- Попыток: **3** (две паузы с экспоненциальным разбросом).
- Проверка наличия **не кэшируется**: склад не резервирует запчасти,
  поэтому старое значение могло бы ввести пользователя в заблуждение.
  Вместо устаревших данных возвращается `UNKNOWN`.

Все значения вынесены в переменные окружения и настраиваются без изменения
кода. Пример — `.env.example`.

## Запуск

В папке уже есть имитатор склада для локальной демонстрации. Он не является
частью решения: сервис заявок работает с любым складом по `WAREHOUSE_BASE_URL`.

```bash
docker compose up --build
```

- Сервис заявок: http://localhost:8080
- Swagger: http://localhost:8080/docs
- Имитатор склада: http://localhost:8081
- Состояние предохранителей: http://localhost:8080/internal/warehouse/state

При необходимости порты переопределяются: `WORK_ORDERS_PORT` и
`WAREHOUSE_PORT`.

Остановка:

```bash
docker compose down -v
```

### Локальный запуск без Docker

Требуется Python 3.12+ (нужны `asyncio.timeout` и `StrEnum`).

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt

# терминал 1
.venv\Scripts\python -m uvicorn stub.warehouse_stub:app --port 8081

# терминал 2
set WAREHOUSE_BASE_URL=http://localhost:8081
.venv\Scripts\python -m uvicorn app.main:app --port 8080
```

Для Linux/macOS замените `.venv\Scripts\` на `.venv/bin/` и `set` на
`export`.

## Проверка сценариев

```bash
# запчастей достаточно
curl "http://localhost:8080/v1/parts/P-42/availability?quantity=3"

# запчастей не хватает
curl "http://localhost:8080/v1/parts/P-43/availability?quantity=5"

# неизвестный артикул — 404, без повторов
curl -i "http://localhost:8080/v1/parts/P-404/availability?quantity=1"

# медленный склад — 200 UNKNOWN/TIMEOUT примерно через 2.5 с
curl "http://localhost:8080/v1/parts/P-SLOW/availability?quantity=1"

# недоступный склад: первые вызовы дают UNKNOWN,
# затем Circuit Breaker размыкается и отвечает CIRCUIT_OPEN
curl "http://localhost:8080/v1/parts/P-DOWN/availability?quantity=1"
curl "http://localhost:8080/v1/parts/P-DOWN/availability?quantity=1"

# просмотр заявки доступен независимо от склада
curl "http://localhost:8080/v1/work-orders/42"
```

Демонстрация изоляции: скрипт запускает 10 медленных проверок склада и
измеряет, за сколько в это время читается заявка.

```bash
.venv\Scripts\python scripts/demo_isolation.py --requests 10
```

Ожидаемый результат: `GET /v1/work-orders/42` отвечает за единицы
миллисекунд, пока все проверки склада ещё ждут.

## Тесты

```bash
.venv\Scripts\python -m pytest
```

Тесты проверяют:

- успешный ответ склада, `available=false`, `404`, `400`;
- повтор после `503` и отсутствие повторов для `4xx`;
- таймаут и `UNKNOWN/TIMEOUT`;
- размыкание и восстановление Circuit Breaker;
- отказ Bulkhead при заполненных слотах;
- скорость просмотра заявки, пока 10 запросов к складу ждут ответа;
- отсутствие обращения к складу при чтении заявки;
- сохранение readiness при открытой цепи Circuit Breaker;
- проброс `X-Request-ID` до склада и обратно.

## Структура

```text
task1-work-order-resilience/
  app/
    api.py             # HTTP-эндпоинты
    config.py          # настройки из переменных окружения
    errors.py          # единый формат ошибок
    main.py            # сборка приложения и lifespan
    metrics.py         # счётчики в памяти
    models.py          # доменные и API-модели
    observability.py   # correlation_id и логирование
    repository.py      # заявка в памяти
    resilience.py      # Circuit Breaker, Bulkhead, RetryPolicy
    service.py         # сценарий проверки наличия
    warehouse.py       # клиент склада по контракту
  contracts/
    warehouse.openapi.json
  scripts/
    demo_isolation.py
  stub/
    warehouse_stub.py  # имитатор склада только для демонстрации
  tests/
  Dockerfile
  docker-compose.yml
  requirements.txt
  requirements-dev.txt
```

Контракт склада лежит в `contracts/warehouse.openapi.json` и соответствует
описанию из задания: `GET /v1/parts/{sku}/availability?quantity=N`, ответы
`200`, `400`, `404`, `503`. Если у проверяющего есть исходный файл контракта,
его можно положить на место этого файла: клиент использует те же поля.
