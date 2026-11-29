import time
import uuid

import pika

from common import connect, log, to_json

PRICES = [
    (70.0, 72.4),
    (72.4, 72.4),
    (72.4, 74.1),
    (74.1, 73.2),
    (73.2, 69.8),
    (69.8, 71.2),
]


def main():
    connection = connect()
    channel = connection.channel()
    channel.exchange_declare(exchange="price.news", exchange_type="fanout", durable=True)
    time.sleep(5)

    while True:
        for previous, current in PRICES:
            event = {
                "event_id": str(uuid.uuid4()),
                "previous_price": previous,
                "price": current,
                "change_pct": round((current - previous) / previous * 100, 2),
                "currency": "USD/баррель",
                "published_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
            channel.basic_publish(
                exchange="price.news",
                routing_key="",
                body=to_json(event),
                properties=pika.BasicProperties(delivery_mode=2),
            )
            log.info(
                "Трейдинг: цена %.2f (%+.2f%%), событие %s",
                current,
                event["change_pct"],
                event["event_id"][:8],
            )
            time.sleep(5)


if __name__ == "__main__":
    main()
