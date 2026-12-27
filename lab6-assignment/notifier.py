import json
import logging
import os
import random
import time
import pika

from messaging import NOTIFIER_QUEUE, get_connection, setup_topology

WORKER_ID = os.getenv("WORKER_ID", "notifier-1")
FAIL_RATE = float(os.getenv("FAIL_RATE", "0.0"))
MAX_RETRIES = 3
BACKOFF_SECONDS = [0.5, 1.0, 2.0]

OUTBOX_FILE = "outbox_emails.log"
PROCESSED_FILE = "processed_notifier_ids.json"

logging.basicConfig(
    level=logging.INFO,
    format=f"%(asctime)s [{WORKER_ID}] [%(levelname)s] %(message)s",
)
logger = logging.getLogger("notifier")


def load_processed_ids() -> set[str]:
    if not os.path.exists(PROCESSED_FILE):
        return set()
    try:
        with open(PROCESSED_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    except Exception:
        return set()


def save_processed_id(message_id: str) -> None:
    ids = load_processed_ids()
    ids.add(message_id)
    with open(PROCESSED_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(ids), f)


def get_retry_count(properties: pika.BasicProperties) -> int:
    headers = properties.headers or {}
    return int(headers.get("x-retry-count", 0))


def republish_with_retry(channel, body: bytes, properties: pika.BasicProperties, retry_count: int) -> None:
    delay = BACKOFF_SECONDS[min(retry_count - 1, len(BACKOFF_SECONDS) - 1)]
    logger.warning(
        "Retrying message_id=%s attempt=%d/%d after %.1fs",
        properties.message_id,
        retry_count,
        MAX_RETRIES,
        delay,
    )
    time.sleep(delay)

    headers = dict(properties.headers or {})
    headers["x-retry-count"] = retry_count

    new_props = pika.BasicProperties(
        delivery_mode=2,
        message_id=properties.message_id,
        content_type=properties.content_type or "application/json",
        headers=headers,
    )
    channel.basic_publish(
        exchange="",
        routing_key=NOTIFIER_QUEUE,
        body=body,
        properties=new_props,
    )


def handle_message(channel, method, properties, body: bytes) -> None:
    msg_id = properties.message_id
    try:
        payload = json.loads(body.decode("utf-8"))
        msg_id = msg_id or payload.get("message_id")
        exam_data = payload.get("data")
        if not msg_id or not isinstance(exam_data, dict):
            raise ValueError("Malformed message payload")
    except Exception as exc:
        logger.error("Malformed message -> DLQ: %s", exc)
        channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
        return

    if msg_id in load_processed_ids():
        logger.info("Duplicate message_id=%s skipped", msg_id)
        channel.basic_ack(delivery_tag=method.delivery_tag)
        return

    retry_count = get_retry_count(properties)

    if random.random() < FAIL_RATE:
        next_retry = retry_count + 1
        if next_retry > MAX_RETRIES:
            logger.error("message_id=%s exceeded %d retries -> DLQ", msg_id, MAX_RETRIES)
            channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
            return

        republish_with_retry(channel, body, properties, next_retry)
        channel.basic_ack(delivery_tag=method.delivery_tag)
        return

    line = (
        f"worker={WORKER_ID} message_id={msg_id} "
        f"exam_id={exam_data.get('exam_id')} course={exam_data.get('course')} "
        f"date={exam_data.get('date')}\n"
    )
    with open(OUTBOX_FILE, "a", encoding="utf-8") as f:
        f.write(line)

    save_processed_id(msg_id)
    channel.basic_ack(delivery_tag=method.delivery_tag)
    logger.info("Sent email for message_id=%s exam_id=%s", msg_id, exam_data.get("exam_id"))


def main():
    connection = get_connection()
    channel = connection.channel()
    setup_topology(channel)
    channel.basic_qos(prefetch_count=1)
    channel.basic_consume(queue=NOTIFIER_QUEUE, on_message_callback=handle_message, auto_ack=False)

    logger.info("Notifier started (FAIL_RATE=%.2f)", FAIL_RATE)
    try:
        channel.start_consuming()
    except KeyboardInterrupt:
        channel.stop_consuming()
    finally:
        connection.close()


if __name__ == "__main__":
    main()