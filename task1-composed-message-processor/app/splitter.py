import time

import pika

from common import connect, from_json, log, to_json

QUEUE = "repair.requests"
SPLIT_QUEUE = "repair.split"


def main():
    connection = connect()
    channel = connection.channel()
    channel.queue_declare(queue=QUEUE, durable=True)
    channel.queue_declare(queue=SPLIT_QUEUE, durable=True)
    channel.basic_qos(prefetch_count=1)

    def handle(ch, method, properties, body):
        request = from_json(body)
        request_id = request["request_id"]

        for work in request["works"]:
            part = {
                "request_id": request_id,
                "well": request["well"],
                "work_type": work,
                "total_parts": len(request["works"]),
                "reply_to": request["reply_to"],
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
            ch.basic_publish(
                exchange="",
                routing_key=SPLIT_QUEUE,
                body=to_json(part),
                properties=pika.BasicProperties(delivery_mode=2, correlation_id=request_id),
            )
            log.info("Разделитель: %s -> часть %s", request_id[:8], work)

        ch.basic_ack(method.delivery_tag)

    channel.basic_consume(queue=QUEUE, on_message_callback=handle, auto_ack=False)
    log.info("Разделитель: ждёт заявки")
    channel.start_consuming()


if __name__ == "__main__":
    main()
