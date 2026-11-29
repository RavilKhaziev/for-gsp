import json
import time
import uuid

import pika

from common import connect, from_json, log, to_json

WELLS = ["W-101", "W-102", "W-103"]


def send_request(channel, well):
    request_id = str(uuid.uuid4())
    reply_queue = f"repair.reply.{request_id}"
    channel.queue_declare(queue=reply_queue, durable=False, auto_delete=True)

    request = {
        "request_id": request_id,
        "well": well,
        "works": ["drilling", "electrical", "logistics"],
        "comment": "Комплексный ремонт скважины",
        "reply_to": reply_queue,
    }
    channel.basic_publish(
        exchange="",
        routing_key="repair.requests",
        body=to_json(request),
        properties=pika.BasicProperties(
            delivery_mode=2,
            correlation_id=request_id,
            reply_to=reply_queue,
        ),
    )
    log.info("Инициатор: заявка %s по скважине %s отправлена", request_id[:8], well)

    deadline = time.time() + 60
    while time.time() < deadline:
        method, properties, body = channel.basic_get(queue=reply_queue, auto_ack=True)
        if method:
            summary = from_json(body)
            log.info(
                "Инициатор: сводная смета по %s:\n%s",
                well,
                json.dumps(summary, ensure_ascii=False, indent=2),
            )
            return True
        channel.connection.process_data_events(time_limit=1)

    log.error("Инициатор: по заявке %s ответ не получен", request_id[:8])
    return False


def main():
    connection = connect()
    channel = connection.channel()
    channel.queue_declare(queue="repair.requests", durable=True)
    for well in WELLS:
        send_request(channel, well)
        time.sleep(1)
    connection.close()


if __name__ == "__main__":
    main()
