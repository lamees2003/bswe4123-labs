import json
import logging
import os
import pika

from messaging import TIMETABLE_QUEUE, get_connection, setup_topology

TIMETABLE_FILE = "timetable.json"
PROCESSED_FILE = "processed_timetable_ids.json"

logging.basicConfig(level=logging.INFO, format="%(asctime)s [timetable] [%(levelname)s] %(message)s")
logger = logging.getLogger("timetable")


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


def load_timetable() -> dict:
    if not os.path.exists(TIMETABLE_FILE):
        return {}
    try:
        with open(TIMETABLE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_timetable(data: dict) -> None:
    with open(TIMETABLE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def handle_message(channel, method, properties, body: bytes) -> None:
    msg_id = properties.message_id
    try:
        payload = json.loads(body.decode("utf-8"))
        msg_id = msg_id or payload.get("message_id")
        exam_data = payload.get("data")
        if not msg_id or not isinstance(exam_data, dict):
            raise ValueError("Malformed message payload")
        exam_id = exam_data.get("exam_id")
        exam_date = exam_data.get("date")
        if not exam_id or not exam_date:
            raise ValueError("Missing exam_id or date")
    except Exception as exc:
        logger.error("Malformed message -> DLQ: %s", exc)
        channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
        return

    if msg_id in load_processed_ids():
        logger.info("Duplicate message_id=%s skipped", msg_id)
        channel.basic_ack(delivery_tag=method.delivery_tag)
        return

    timetable = load_timetable()
    day_exams = timetable.setdefault(exam_date, [])
    if not any(item.get("exam_id") == exam_id for item in day_exams):
        day_exams.append(exam_data)

    save_timetable(timetable)
    save_processed_id(msg_id)
    channel.basic_ack(delivery_tag=method.delivery_tag)
    logger.info("Recorded exam_id=%s on date=%s", exam_id, exam_date)


def main():
    connection = get_connection()
    channel = connection.channel()
    setup_topology(channel)
    channel.basic_qos(prefetch_count=1)
    channel.basic_consume(queue=TIMETABLE_QUEUE, on_message_callback=handle_message, auto_ack=False)

    logger.info("Timetable service started")
    try:
        channel.start_consuming()
    except KeyboardInterrupt:
        channel.stop_consuming()
    finally:
        connection.close()


if __name__ == "__main__":
    main()