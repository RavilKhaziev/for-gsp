import os
import time

import pika

from common import connect, from_json, log, to_json

WORK_TYPE = os.getenv("WORK_TYPE", "drilling")
CONTRACTOR = os.getenv("CONTRACTOR_NAME", WORK_TYPE)
PRICE = int(os.getenv("BASE_PRICE", "100000"))
DAYS = int(os.getenv("BASE_DAYS", "3"))
QUEUE = f"repair.{WORK_TYPE}"
RESULTS_QUEUE = "repair.results"
WORK_EXCHANGE = "repair.work"


def main():
    connection = connect()
    channel = connection.channel()
    channel.exchange_declare(exchange=WORK_EXCHANGE, exchange_type="direct", durable=True)
    channel.queue_declare(queue=QUEUE, durable=True)
    channel.queue_bind(queue=QUEUE, exchange=WORK_EXCHANGE, routing_key=WORK_TYPE)
    channel.queue_declare(queue=RESULTS_QUEUE, durable=True)
    channel.basic_qos(prefetch_count=1)

    def handle(ch, method, properties, body):
        part = from_json(body)
        log.info("%s: расчёт по %s, заявка %s", CONTRACTOR, part["well"], part["request_id"][:8])
        time.sleep(1)

        result = {
            "request_id": part["request_id"],
            "well": part["well"],
            "work_type": WORK_TYPE,
            "contractor": CONTRACTOR,
            "price": PRICE,
            "days": DAYS,
            "total_parts": part["total_parts"],
            "reply_to": part["reply_to"],
            "calculated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        ch.basic_publish(
            exchange="",
            routing_key=RESULTS_QUEUE,
            body=to_json(result),
            properties=pika.BasicProperties(
                delivery_mode=2,
                correlation_id=part["request_id"],
            ),
        )
        log.info("%s: результат %s отправлен агрегатору", CONTRACTOR, part["request_id"][:8])
        ch.basic_ack(method.delivery_tag)

    channel.basic_consume(queue=QUEUE, on_message_callback=handle, auto_ack=False)
    log.info("%s: ждёт заявки на %s", CONTRACTOR, WORK_TYPE)
    channel.start_consuming()


if __name__ == "__main__":
    main()
