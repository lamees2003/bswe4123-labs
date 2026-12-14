# Lab 4: Exam Scheduler Observable (`BSWE4123`)

## Architecture Overview
- **Exam Scheduler Service (`scheduler_service.py`, port `8000`)**: Validates incoming exam requests (`POST /exams`), attaches/propagates a `request_id` header and JSON log field across retries, retries transient `5xx`/network failures with backoff, maps room/scheduling errors cleanly, and returns standardized error responses.
- **Room Booking Service (`booking_service.py`, port `8001`)**: Receives booking requests (`POST /bookings`) with `request_id`, simulates transient failures (`FAILURE_RATE=0.3`), prevents overlapping room reservations, and writes structured JSON logs.

## Running Locally
1. Install dependencies:
   ```powershell
   python -m pip install fastapi uvicorn httpx