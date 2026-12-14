import asyncio
import json
import os
import re
import time
import uuid
from datetime import date, datetime
import httpx
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI(title="Exam Scheduler Service")

COURSE_RE = re.compile(r"^[A-Z]{2,6}\d{2,5}$")
EXAM_ID_RE = re.compile(r"^EX-\d{4}-\d+$")

BOOKING_URL = os.getenv("BOOKING_SERVICE_URL", "http://127.0.0.1:8001/bookings")
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))
RETRY_BACKOFF_SEC = float(os.getenv("RETRY_BACKOFF_SEC", "0.2"))
REQUEST_TIMEOUT_SEC = float(os.getenv("REQUEST_TIMEOUT_SEC", "2.0"))
LOG_FILE = os.getenv("SCHEDULER_LOG_FILE", "scheduler_service.log")

SCHEDULED_EXAMS: list[dict] = []


def write_log(entry: dict) -> None:
    line = json.dumps(entry, ensure_ascii=False)
    print(line, flush=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def err_payload(request_id: str, code: str, message: str, details: list[str] | None = None) -> dict:
    body: dict = {"request_id": request_id, "error": {"code": code, "message": message}}
    if details:
        body["error"]["details"] = details
    return body


def validate_exam_data(data: dict) -> list[str]:
    errors: list[str] = []

    course_code = str(data.get("course_code", "")).strip()
    if not COURSE_RE.match(course_code):
        errors.append("course_code must match pattern like CS101 or BSWE4123")

    exam_id = str(data.get("exam_id", "")).strip()
    if not EXAM_ID_RE.match(exam_id):
        errors.append("exam_id must match pattern like EX-2026-101")

    start_hour = data.get("start_hour")
    end_hour = data.get("end_hour")
    if (
        isinstance(start_hour, bool)
        or isinstance(end_hour, bool)
        or not isinstance(start_hour, int)
        or not isinstance(end_hour, int)
    ):
        errors.append("start_hour and end_hour must be integers")
    elif end_hour <= start_hour:
        errors.append("end_hour must be after start_hour")

    students = data.get("students")
    if isinstance(students, bool) or not isinstance(students, int) or not (1 <= students <= 500):
        errors.append("students must be an integer between 1 and 500")

    day_str = str(data.get("day", "")).strip()
    try:
        day_val = datetime.strptime(day_str, "%Y-%m-%d").date()
        if day_val < date.today():
            errors.append("day must not be in the past")
    except ValueError:
        errors.append("day must be a valid date in YYYY-MM-DD format")

    return errors


@app.post("/exams")
async def schedule_exam(
    req: Request,
    x_request_id: str | None = Header(default=None),
):
    start_ts = time.perf_counter()
    request_id = x_request_id or f"req-{uuid.uuid4().hex[:10]}"

    try:
        raw_body = await req.json()
    except Exception:
        duration_ms = round((time.perf_counter() - start_ts) * 1000, 2)
        write_log({
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "service": "exam-scheduler",
            "request_id": request_id,
            "status": 422,
            "duration_ms": duration_ms,
            "reason": "invalid JSON body",
        })
        return JSONResponse(
            status_code=422,
            content=err_payload(request_id, "INVALID_JSON", "Request body must be valid JSON"),
        )

    errors = validate_exam_data(raw_body if isinstance(raw_body, dict) else {})
    if errors:
        duration_ms = round((time.perf_counter() - start_ts) * 1000, 2)
        write_log({
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "service": "exam-scheduler",
            "request_id": request_id,
            "status": 422,
            "duration_ms": duration_ms,
            "reason": "validation_failed",
            "details": errors,
        })
        return JSONResponse(
            status_code=422,
            content=err_payload(request_id, "VALIDATION_ERROR", "Invalid exam request", errors),
        )

    last_failure_reason = "unknown"
    last_status = 502

    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SEC) as client:
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                resp = await client.post(
                    BOOKING_URL,
                    json=raw_body,
                    headers={"X-Request-ID": request_id},
                )
            except httpx.TimeoutException:
                last_failure_reason = "room_booking_timeout"
                last_status = 504
                write_log({
                    "timestamp": datetime.utcnow().isoformat() + "Z",
                    "service": "exam-scheduler",
                    "request_id": request_id,
                    "event": "retry_scheduled" if attempt < MAX_RETRIES else "attempt_failed",
                    "attempt": attempt,
                    "reason": last_failure_reason,
                })
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(RETRY_BACKOFF_SEC * attempt)
                    continue
                break
            except httpx.RequestError:
                last_failure_reason = "room_booking_unreachable"
                last_status = 503
                write_log({
                    "timestamp": datetime.utcnow().isoformat() + "Z",
                    "service": "exam-scheduler",
                    "request_id": request_id,
                    "event": "retry_scheduled" if attempt < MAX_RETRIES else "attempt_failed",
                    "attempt": attempt,
                    "reason": last_failure_reason,
                })
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(RETRY_BACKOFF_SEC * attempt)
                    continue
                break

            if resp.status_code == 201:
                booking_data = resp.json().get("booking", {})
                exam_record = {
                    "exam_id": raw_body["exam_id"],
                    "course_code": raw_body["course_code"],
                    "day": raw_body["day"],
                    "start_hour": raw_body["start_hour"],
                    "end_hour": raw_body["end_hour"],
                    "students": raw_body["students"],
                    "room_id": booking_data.get("room_id"),
                }
                SCHEDULED_EXAMS.append(exam_record)
                duration_ms = round((time.perf_counter() - start_ts) * 1000, 2)
                write_log({
                    "timestamp": datetime.utcnow().isoformat() + "Z",
                    "service": "exam-scheduler",
                    "request_id": request_id,
                    "event": "exam_scheduled",
                    "attempt": attempt,
                    "status": 201,
                    "duration_ms": duration_ms,
                })
                return JSONResponse(
                    status_code=201,
                    content={"request_id": request_id, "exam": exam_record},
                )

            if resp.status_code == 409:
                duration_ms = round((time.perf_counter() - start_ts) * 1000, 2)
                write_log({
                    "timestamp": datetime.utcnow().isoformat() + "Z",
                    "service": "exam-scheduler",
                    "request_id": request_id,
                    "event": "no_room_conflict",
                    "attempt": attempt,
                    "status": 409,
                    "duration_ms": duration_ms,
                    "reason": "no_room_available",
                })
                return JSONResponse(
                    status_code=409,
                    content=err_payload(request_id, "NO_ROOM_AVAILABLE", "No free room available for this exam"),
                )

            if resp.status_code == 422:
                duration_ms = round((time.perf_counter() - start_ts) * 1000, 2)
                details = resp.json().get("error", {}).get("details", [])
                write_log({
                    "timestamp": datetime.utcnow().isoformat() + "Z",
                    "service": "exam-scheduler",
                    "request_id": request_id,
                    "event": "validation_rejected_by_booking",
                    "attempt": attempt,
                    "status": 422,
                    "duration_ms": duration_ms,
                    "reason": "validation_failed",
                })
                return JSONResponse(
                    status_code=422,
                    content=err_payload(request_id, "VALIDATION_ERROR", "Invalid exam request", details),
                )

            last_failure_reason = f"booking_service_status_{resp.status_code}"
            last_status = 502
            write_log({
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "service": "exam-scheduler",
                "request_id": request_id,
                "event": "retry_scheduled" if attempt < MAX_RETRIES else "attempt_failed",
                "attempt": attempt,
                "status": resp.status_code,
                "reason": last_failure_reason,
            })
            if attempt < MAX_RETRIES:
                await asyncio.sleep(RETRY_BACKOFF_SEC * attempt)

    duration_ms = round((time.perf_counter() - start_ts) * 1000, 2)
    write_log({
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "service": "exam-scheduler",
        "request_id": request_id,
        "event": "request_failed",
        "status": last_status,
        "duration_ms": duration_ms,
        "reason": last_failure_reason,
    })
    code_map = {
        504: ("GATEWAY_TIMEOUT", "Room Booking Service took too long to respond"),
        503: ("SERVICE_UNAVAILABLE", "Room Booking Service could not be reached"),
        502: ("BAD_GATEWAY", "Room Booking Service failed after all retries"),
    }
    err_code, err_msg = code_map.get(last_status, ("BAD_GATEWAY", "Room Booking Service failed after all retries"))
    return JSONResponse(
        status_code=last_status,
        content=err_payload(request_id, err_code, err_msg),
    )