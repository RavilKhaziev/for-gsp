import json
import logging
import os
import time

import pika

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s | %(message)s")
logging.getLogger("pika").setLevel(logging.WARNING)
log = logging.getLogger(os.getenv("SERVICE_NAME", "app"))


def connect():
    params = pika.ConnectionParameters(
        host=os.getenv("RABBIT_HOST", "rabbitmq"),
        port=int(os.getenv("RABBIT_PORT", "5672")),
        credentials=pika.PlainCredentials(
            os.getenv("RABBIT_USER", "guest"),
            os.getenv("RABBIT_PASS", "guest"),
        ),
        heartbeat=30,
        blocked_connection_timeout=30,
    )
    while True:
        try:
            return pika.BlockingConnection(params)
        except Exception as error:
            log.warning("RabbitMQ недоступен (%s), повтор через 2 с", error)
            time.sleep(2)


def to_json(data):
    return json.dumps(data, ensure_ascii=False).encode()


def from_json(body):
    return json.loads(body.decode())
