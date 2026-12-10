import pika

from common import connect, from_json, log, to_json

RESULTS_QUEUE = "repair.results"
pending = {}


def main():
    connection = connect()
    channel = connection.channel()
    channel.queue_declare(queue=RESULTS_QUEUE, durable=True)
    channel.basic_qos(prefetch_count=1)

    def handle(ch, method, properties, body):
        result = from_json(body)
        request_id = result.get("request_id", "")
        work_type = result.get("work_type")

        state = pending.setdefault(
            request_id,
            {
                "expected": result.get("total_parts", 0),
                "results": {},
                "reply_to": result.get("reply_to"),
                "well": result.get("well"),
            },
        )

        if work_type in state["results"]:
            log.info("Агрегатор: дубль %s/%s пропущен", request_id[:8], work_type)
            ch.basic_ack(method.delivery_tag)
            return

        state["results"][work_type] = result
        log.info(
            "Агрегатор: %s получил %s (%d/%d)",
            request_id[:8],
            work_type,
            len(state["results"]),
            state["expected"],
        )

        if len(state["results"]) == state["expected"]:
            works = [state["results"][work] for work in sorted(state["results"])]
            summary = {
                "request_id": request_id,
                "well": state["well"],
                "works": [
                    {
                        "work_type": item["work_type"],
                        "contractor": item["contractor"],
                        "price": item["price"],
                        "days": item["days"],
                    }
                    for item in works
                ],
                "total_price": sum(item["price"] for item in works),
                "total_days": max(item["days"] for item in works),
                "status": "смета готова",
            }
            ch.basic_publish(
                exchange="",
                routing_key=state["reply_to"],
                body=to_json(summary),
                properties=pika.BasicProperties(
                    delivery_mode=1,
                    correlation_id=request_id,
                ),
            )
            log.info("Агрегатор: смета по %s отправлена инициатору", request_id[:8])
            del pending[request_id]

        ch.basic_ack(method.delivery_tag)

    channel.basic_consume(queue=RESULTS_QUEUE, on_message_callback=handle, auto_ack=False)
    log.info("Агрегатор: ждёт расчёты")
    channel.start_consuming()


if __name__ == "__main__":
    main()
