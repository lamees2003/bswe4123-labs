 # Lab Assignment 5: A Safe Client for the Exams Office

## How to Run

1. Start the Room Booking Service (Terminal 1):
   ```bash
   uvicorn booking_service:app --port 8001

 * Start the Exam Scheduler Service (Terminal 2):
   uvicorn scheduler_service:app --port 8002

 * Run CLI commands (Terminal 3):
   python exams.py rooms
python exams.py schedule --exam-id EX001 --course BSWE4123 --room-id R101 --slot 2026-12-25T10:00
python exams.py show EX001
python exams.py schedule-batch exams_batch.csv

Step 3 Experiments & Counts
1. Stop Halfway and Re-run
 * Partial run (--limit 15): stops after the first 15 rows safely using unique idempotency keys derived from exam_id.
 * Full re-run (exams_batch.csv): reuses the same keys without double-booking any exam.
2. Scheduler Dropping First Replies (--drop-first)
 * Command: python exams.py schedule-batch exams_batch.csv --drop-first
 * Summary counts: new=0, replayed=30, rejected=2, unknown=0 (when the first reply is dropped after booking, the client retries with the same Idempotency-Key and receives the saved replayed result without creating duplicate bookings).
3. Trail of One Exam Whose First Reply Was Lost
 * Exam ID: EX101 (Idempotency Key: batch-exam-EX101)
 * Client log (client.log): records the initial timeout/retry attempt with Idempotency-Key: batch-exam-EX101 and the retry returning replayed.
 * Scheduler log (scheduler_service.log): records exam_scheduled on the first execution, first_reply_dropped, and exam_replayed on the retry with the same key.
 * Booking Service log (booking_service.log): records a single booking_created event for EX101 with no duplicate booking.
Step 4 Latency Report (p50 and p95)
| Component | p50 (ms) | p95 (ms) |
|---|---|---|
| Client (exams.py) | 10.48 | 6046.95 |
| Exam Scheduler (scheduler_service.py) | 0.12 | 24.09 |
| Room Booking Service (booking_service.py) | 0.03 | 0.04 |
Explanation of Differences
 * Room Booking Service has the lowest latency (p50=0.03 ms, p95=0.04 ms) because it validates the room and slot in memory and records the booking directly.
 * Exam Scheduler has higher latency (p50=0.12 ms, p95=24.09 ms) because it validates the exam request, checks and stores the Idempotency-Key, makes an HTTP request to booking_service, and processes the response.
 * Client (exams.py) has the highest latency (p50=10.48 ms, p95=6046.95 ms) because it measures full end-to-end HTTP round-trip time plus timeout and retry delays whenever first replies are dropped.
 * 
