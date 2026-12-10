import pika

from common import connect, from_json, log

WORK_TYPES = ("drilling", "electrical", "logistics")
SPLIT_QUEUE = "repair.split"
WORK_EXCHANGE = "repair.work"


def main():
    connection = connect()
    channel = connection.channel()
    channel.queue_declare(queue=SPLIT_QUEUE, durable=True)
    channel.exchange_declare(exchange=WORK_EXCHANGE, exchange_type="direct", durable=True)

    for work in WORK_TYPES:
        channel.queue_declare(queue=f"repair.{work}", durable=True)
        channel.queue_bind(queue=f"repair.{work}", exchange=WORK_EXCHANGE, routing_key=work)

    channel.basic_qos(prefetch_count=1)

    def handle(ch, method, properties, body):
        part = from_json(body)
        work = part["work_type"]

        ch.basic_publish(
            exchange=WORK_EXCHANGE,
            routing_key=work,
            body=body,
            properties=pika.BasicProperties(
                delivery_mode=2,
                correlation_id=part["request_id"],
            ),
        )
        log.info("Маршрутизатор: %s -> %s", part["request_id"][:8], work)
        ch.basic_ack(method.delivery_tag)

    channel.basic_consume(queue=SPLIT_QUEUE, on_message_callback=handle, auto_ack=False)
    log.info("Маршрутизатор: ждёт части заявок")
    channel.start_consuming()


if __name__ == "__main__":
    main()
