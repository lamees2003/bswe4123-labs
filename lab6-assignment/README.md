# Lab Assignment 6: Exam Events for Everyone Who Needs Them

**Student Name:** لميس رائد محمد أبو عيسى (Lamees Raed Mohammad Abu Eissa)  
**Student ID:** 120210116  
**Course:** BSWE4123

## Run Commands

1. **Start RabbitMQ (Docker):**
   ```powershell
   docker run -d --name rabbitmq-lab6 -p 5672:5672 -p 15672:15672 rabbitmq:3-management
   ```

2. **Start Timetable Service:**
   ```powershell
   python timetable_service.py
   ```

3. **Start Notifier Workers (with 30% failure rate):**
   ```powershell
   $env:WORKER_ID="notifier-1"; $env:FAIL_RATE="0.3"; python notifier.py
   ```
   ```powershell
   $env:WORKER_ID="notifier-2"; $env:FAIL_RATE="0.3"; python notifier.py
   ```

4. **Start Exam Scheduler Service:**
   ```powershell
   uvicorn scheduler_service:app --host 127.0.0.1 --port 8000
   ```

5. **Send 30 Exams (and stop `notifier-2` halfway using `Ctrl+C`):**
   ```powershell
   python -c "import httpx; [httpx.post('[http://127.0.0.1:8000/exams](http://127.0.0.1:8000/exams)', json={'exam_id': f'EX{i:03d}', 'course': 'BSWE4123', 'date': f'2026-12-{(i%5)+1:02d}'}) for i in range(1, 31)]; print('Sent 30 exams')"
   ```

## Step 4 Results

* **Total exams scheduled:** 30
* **Emails per worker:**
  * `notifier-1`: 30
  * `notifier-2`: 0 (stopped with `Ctrl+C` during the run, `notifier-1` handled all remaining messages)
* **Total emails sent (`outbox_emails.log`):** 30
* **Unique exams in `timetable.json`:** 30 (every exam appears exactly once)
* **Dead-Letter Queue (`exams.dlq`):** 0 messages
* **Retries:** Verified in worker logs with exponential backoff (`0.5s`, `1.0s`, `2.0s`, max 3 attempts)

## Sample Log Trail for a Retried Event (`EX030`)

```text
2026-12-27 12:57:10,268 [INFO] Published exam.scheduled message_id=fbcd2cd5-fac1-41a5-816a-dc2ace88a1a9
2026-12-27 12:57:16,878 [WARNING] Retrying message_id=fbcd2cd5-fac1-41a5-816a-dc2ace88a1a9 attempt=2/3 after 1.0s
2026-12-27 12:57:19,930 [INFO] Sent email for message_id=fbcd2cd5-fac1-41a5-816a-dc2ace88a1a9 exam_id=EX030
```
