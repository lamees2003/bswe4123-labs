import json
import logging
import uuid
import pika

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("messaging")

RABBITMQ_HOST = "localhost"
EXCHANGE_NAME = "exams.topic"
DLX_NAME = "exams.dlx"
DLQ_NAME = "exams.dlq"
ROUTING_KEY = "exam.scheduled"

NOTIFIER_QUEUE = "notifier.queue"
TIMETABLE_QUEUE = "timetable.queue"


def get_connection():
    params = pika.ConnectionParameters(
        host=RABBITMQ_HOST,
        heartbeat=600,
        blocked_connection_timeout=300,
    )
    return pika.BlockingConnection(params)


def setup_topology(channel):
    channel.exchange_declare(exchange=EXCHANGE_NAME, exchange_type="topic", durable=True)

    channel.exchange_declare(exchange=DLX_NAME, exchange_type="fanout", durable=True)
    channel.queue_declare(queue=DLQ_NAME, durable=True)
    channel.queue_bind(exchange=DLX_NAME, queue=DLQ_NAME)

    args = {"x-dead-letter-exchange": DLX_NAME}

    channel.queue_declare(queue=NOTIFIER_QUEUE, durable=True, arguments=args)
    channel.queue_bind(exchange=EXCHANGE_NAME, queue=NOTIFIER_QUEUE, routing_key=ROUTING_KEY)

    channel.queue_declare(queue=TIMETABLE_QUEUE, durable=True, arguments=args)
    channel.queue_bind(exchange=EXCHANGE_NAME, queue=TIMETABLE_QUEUE, routing_key=ROUTING_KEY)


def publish_exam_scheduled(exam_data: dict) -> str | None:
    message_id = str(uuid.uuid4())
    payload = {
        "message_id": message_id,
        "event": ROUTING_KEY,
        "data": exam_data,
    }
    try:
        connection = get_connection()
        channel = connection.channel()
        setup_topology(channel)

        channel.basic_publish(
            exchange=EXCHANGE_NAME,
            routing_key=ROUTING_KEY,
            body=json.dumps(payload),
            properties=pika.BasicProperties(
                delivery_mode=2,
                message_id=message_id,
                content_type="application/json",
            ),
        )
        connection.close()
        logger.info("Published %s message_id=%s", ROUTING_KEY, message_id)
        return message_id
    except Exception as exc:
        logger.error("Failed to publish %s (broker may be down): %s", ROUTING_KEY, exc)
        return None