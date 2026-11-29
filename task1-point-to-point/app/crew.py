import os
import random
import time

from common import connect, from_json, log

CREW = os.getenv("CREW_NAME", "Бригада")
QUEUE = "repair.requests"
seen = set()


def main():
    connection = connect()
    channel = connection.channel()
    channel.queue_declare(queue=QUEUE, durable=True)
    channel.basic_qos(prefetch_count=1)

    def handle(ch, method, properties, body):
        request = from_json(body)
        request_id = request["request_id"]
        well = request["well"]

        if request_id in seen:
            log.info("%s: дубль заявки %s пропущен", CREW, request_id[:8])
            ch.basic_ack(method.delivery_tag)
            return

        log.info("%s: ВЗЯЛА заявку %s по скважине %s", CREW, request_id[:8], well)
        time.sleep(random.uniform(1, 3))
        seen.add(request_id)
        log.info("%s: заявка %s выполнена", CREW, request_id[:8])
        ch.basic_ack(method.delivery_tag)

    channel.basic_consume(queue=QUEUE, on_message_callback=handle, auto_ack=False)
    log.info("%s: ждёт заявки", CREW)
    channel.start_consuming()


if __name__ == "__main__":
    main()
