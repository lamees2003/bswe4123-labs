 Lab Assignment 7: The Exam System in One Command

Student: لميس رائد محمد أبو عيسى

Student ID: 120210116

Course: BSWE4123 — Lab Assignment 7

One-Command Startup

docker compose up --build -d



Service Discovery & Published Ports

* Services communicate strictly by Docker Compose service name (rabbitmq, room-booking, exam-scheduler) with configuration loaded from .env (no hardcoded IP addresses or localhost between services).

* Only exam-scheduler (8001:8001) and the RabbitMQ management UI (15672:15672) are published on the host; room-booking is exposed internally on port 8000.

docker compose ps

NAME IMAGE COMMAND SERVICE CREATED STATUS PORTS

lab7-assignment-exam-scheduler-1 lab7-assignment-exam-scheduler "uvicorn exam_schedu..." exam-scheduler 2 minutes ago Up 2 minutes (healthy) 0.0.0.0:8001->8001/tcp

lab7-assignment-notifier-1 lab7-assignment-notifier "python -u consumers..." notifier 2 minutes ago Up About a minute

lab7-assignment-notifier-2 lab7-assignment-notifier "python -u consumers..." notifier 2 minutes ago Up About a minute

lab7-assignment-notifier-3 lab7-assignment-notifier "python -u consumers..." notifier 2 minutes ago Up About a minute

lab7-assignment-rabbitmq-1 rabbitmq:3.13-management "docker-entrypoint.s..." rabbitmq 2 minutes ago Up 2 minutes (healthy) 0.0.0.0:15672->15672/tcp

lab7-assignment-room-booking-1 lab7-assignment-room-booking "uvicorn room_bookin..." room-booking 4 minutes ago Up 3 minutes (healthy) 8000/tcp



Step 1 — Dockerfile, .dockerignore, Non-Root User & Rebuild Metrics

* Image sizes (docker images):

* lab7-assignment-room-booking:latest: 241MB

* lab7-assignment-exam-scheduler:latest: 241MB

* lab7-assignment-notifier:latest: 241MB

* Layer caching & non-root execution: requirements.txt is installed before copying application code, .dockerignore excludes unnecessary artifacts, and containers run as non-root user appuser.

* Rebuild time after editing one .py file (room_booking/main.py): 14.16s (Measure-Command { docker compose build room-booking }).

Step 2 — compose.yaml & Environment Configuration

* Configured rabbitmq, room-booking, exam-scheduler, and notifier with env_file: .env.

* Kept room-booking internal (expose: ["8000"]) and published only exam-scheduler (8001) and RabbitMQ UI (15672) on the host.

Step 3 — Health Checks, Backoff & Failure/Recovery Logs

* Added /health/live and /health/ready to both room-booking and exam-scheduler, wired depends_on with condition: service_healthy, and added exponential backoff reconnection in consumers/notifier.py.

* Stopping room-booking (docker compose stop room-booking):

* exam-scheduler health transitioned to unhealthy.

* GET /health/ready and POST /schedule-batch returned 503 Service Unavailable ({"error":"room-booking unavailable","detail":""}).

* Recovery (docker compose start room-booking):

* room-booking returned to healthy, and exam-scheduler GET /health/ready recovered to 200 OK.

* Sample logs:

exam-scheduler-1 | INFO: 127.0.0.1:44376 - "GET /health/ready HTTP/1.1" 503 Service Unavailable

exam-scheduler-1 | INFO: 172.19.0.1:59872 - "POST /schedule-batch?count=5 HTTP/1.1" 503 Service Unavailable

exam-scheduler-1 | INFO: 127.0.0.1:34816 - "GET /health/ready HTTP/1.1" 200 OK



Step 4 — Scaling notifier & room-booking Analysis

* Scaling notifier to 3 replicas (docker compose up -d --scale notifier=3):

* Sent 30 exams via POST /schedule-batch?count=30 with a durable queue (durable=True), basic_qos(prefetch_count=1), and manual basic_ack so RabbitMQ distributes messages across notifier-1, notifier-2, and notifier-3.

* Sample processed log lines:

notifier-2 | [bb3a57ca9db0] Processed exam=EXAM-27 room=Hall-3

notifier-2 | [bb3a57ca9db0] Processed exam=EXAM-30 room=Hall-1



* Can room-booking run as 3 copies today?

* No, not safely. In the current implementation, bookings is an in-memory dictionary inside each container without shared persistence or atomic uniqueness constraints, so replicas do not share state and can suffer race conditions or double bookings.

* What would have to change:

* Move booking storage to a shared database (such as PostgreSQL).

* Enforce unique constraints, transactions, or row-level locks (with_for_update()) to prevent conflicting bookings.

* Keep room-booking stateless behind a load balancer.

