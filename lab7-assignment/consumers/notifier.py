import json
import os
import socket
import time
import pika

HOST = os.getenv("RABBITMQ_HOST", "rabbitmq")
PORT = int(os.getenv("RABBITMQ_PORT", "5672"))
USER = os.getenv("RABBITMQ_DEFAULT_USER", "guest")
PASS = os.getenv("RABBITMQ_DEFAULT_PASS", "guest")
QUEUE_NAME = os.getenv("EXAM_QUEUE", "exam_notifications")
WORKER_ID = socket.gethostname()

def connect_with_backoff():
    delay = 1
    max_delay = 16
    while True:
        try:
            creds = pika.PlainCredentials(USER, PASS)
            params = pika.ConnectionParameters(host=HOST, port=PORT, credentials=creds)
            conn = pika.BlockingConnection(params)
            print(f"[{WORKER_ID}] Connected to RabbitMQ at {HOST}:{PORT}", flush=True)
            return conn
        except Exception as exc:
            print(f"[{WORKER_ID}] RabbitMQ unavailable ({exc}); retry in {delay}s", flush=True)
            time.sleep(delay)
            delay = min(delay * 2, max_delay)

def main():
    conn = connect_with_backoff()
    ch = conn.channel()
    ch.queue_declare(queue=QUEUE_NAME, durable=True)
    ch.basic_qos(prefetch_count=1)

    def callback(ch, method, properties, body):
        data = json.loads(body.decode("utf-8"))
        print(f"[{WORKER_ID}] Processed exam={data.get('exam_id')} room={data.get('room')}", flush=True)
        ch.basic_ack(delivery_tag=method.delivery_tag)

    ch.basic_consume(queue=QUEUE_NAME, on_message_callback=callback)
    print(f"[{WORKER_ID}] Waiting for messages on {QUEUE_NAME}...", flush=True)
    ch.start_consuming()

if __name__ == "__main__":
    main()
