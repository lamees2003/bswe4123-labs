 # Lab Assignment 4: Making the Exam Scheduler Observable (`BSWE4123`)

## Architecture Overview
- **Exam Scheduler Service (`scheduler_service.py`, port `8000`)**: Validates incoming exam scheduling requests (`POST /exams`), generates or forwards a consistent `request_id` across all downstream calls and retries, retries transient `5xx`/network failures with backoff, maps downstream/domain errors to clear HTTP status codes, and writes structured JSON logs.
- **Room Booking Service (`booking_service.py`, port `8001`)**: Validates room booking requests (`POST /bookings`), propagates `request_id` in structured JSON logs and error responses, simulates transient failures (`FAILURE_RATE=0.3`), and prevents double-booking overlapping time slots.

## Running Locally
1. Install dependencies:
   ```powershell
   python -m pip install fastapi uvicorn httpx