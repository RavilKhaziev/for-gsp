import os

from common import connect, from_json, log

DEPARTMENT = os.getenv("DEPARTMENT_NAME", "Отдел")
QUEUE = os.getenv("QUEUE_NAME", "department")
MIN_CHANGE = float(os.getenv("MIN_CHANGE", "0"))
seen = set()


def main():
    connection = connect()
    channel = connection.channel()
    channel.exchange_declare(exchange="price.news", exchange_type="fanout", durable=True)
    channel.queue_declare(queue=QUEUE, durable=True)
    channel.queue_bind(queue=QUEUE, exchange="price.news")
    channel.basic_qos(prefetch_count=1)

    def handle(ch, method, properties, body):
        event = from_json(body)
        event_id = event["event_id"]

        if event_id in seen:
            log.info("%s: дубль события %s пропущен", DEPARTMENT, event_id[:8])
            ch.basic_ack(method.delivery_tag)
            return

        seen.add(event_id)

        if abs(event["change_pct"]) < MIN_CHANGE:
            log.info(
                "%s: изменение %.2f%% ниже порога %.2f%%, пропуск",
                DEPARTMENT,
                event["change_pct"],
                MIN_CHANGE,
            )
            ch.basic_ack(method.delivery_tag)
            return

        log.info(
            "%s: своя копия: %.2f %s (%+.2f%%)",
            DEPARTMENT,
            event["price"],
            event["currency"],
            event["change_pct"],
        )
        ch.basic_ack(method.delivery_tag)

    channel.basic_consume(queue=QUEUE, on_message_callback=handle, auto_ack=False)
    log.info("%s: подписан на новости цен", DEPARTMENT)
    channel.start_consuming()


if __name__ == "__main__":
    main()
