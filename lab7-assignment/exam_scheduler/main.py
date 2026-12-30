import json
import os
import httpx
import pika
from fastapi import FastAPI, Response, status

app = FastAPI(title="Exam Scheduler")

ROOM_BOOKING_URL = os.getenv("ROOM_BOOKING_URL", "http://room-booking:8000")
RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "rabbitmq")
RABBITMQ_PORT = int(os.getenv("RABBITMQ_PORT", "5672"))
RABBITMQ_USER = os.getenv("RABBITMQ_DEFAULT_USER", "guest")
RABBITMQ_PASS = os.getenv("RABBITMQ_DEFAULT_PASS", "guest")
QUEUE_NAME = os.getenv("EXAM_QUEUE", "exam_notifications")

def publish_notification(payload: dict):
    creds = pika.PlainCredentials(RABBITMQ_USER, RABBITMQ_PASS)
    params = pika.ConnectionParameters(host=RABBITMQ_HOST, port=RABBITMQ_PORT, credentials=creds)
    conn = pika.BlockingConnection(params)
    ch = conn.channel()
    ch.queue_declare(queue=QUEUE_NAME, durable=True)
    ch.basic_publish(
        exchange="",
        routing_key=QUEUE_NAME,
        body=json.dumps(payload).encode("utf-8"),
        properties=pika.BasicProperties(delivery_mode=2),
    )
    conn.close()

@app.get("/health/live")
def health_live():
    return {"status": "alive"}

@app.get("/health/ready")
async def health_ready(response: Response):
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            r = await client.get(f"{ROOM_BOOKING_URL}/health/ready")
        if r.status_code == 200:
            return {"status": "ready", "room_booking": "up"}
    except Exception:
        pass
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "not_ready", "room_booking": "down"}

@app.post("/schedule-batch")
async def schedule_batch(count: int = 30, response: Response = None):
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            for i in range(1, count + 1):
                exam_id = f"EXAM-{i:02d}"
                r = await client.post(f"{ROOM_BOOKING_URL}/bookings/{exam_id}", params={"room": f"Hall-{(i % 5) + 1}"})
                r.raise_for_status()
                publish_notification({"exam_id": exam_id, "room": f"Hall-{(i % 5) + 1}"})
        return {"scheduled": count, "queue": QUEUE_NAME}
    except Exception as exc:
        if response is not None:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"error": "room-booking unavailable", "detail": str(exc)}
