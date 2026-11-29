import time
import uuid

import pika

from common import connect, log, to_json

WELLS = [f"W-{number}" for number in range(101, 109)]


def main():
    connection = connect()
    channel = connection.channel()
    channel.queue_declare(queue="repair.requests", durable=True)

    for well in WELLS:
        request = {
            "request_id": str(uuid.uuid4()),
            "well": well,
            "problem": "Течь в насосно-компрессорной трубе",
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        channel.basic_publish(
            exchange="",
            routing_key="repair.requests",
            body=to_json(request),
            properties=pika.BasicProperties(delivery_mode=2),
        )
        log.info("Диспетчер: заявка %s на скважину %s", request["request_id"][:8], well)
        time.sleep(1)

    connection.close()


if __name__ == "__main__":
    main()
