import asyncio
import json
import os
import random
import re
import time
import uuid
from datetime import date, datetime
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI(title="Room Booking Service")

COURSE_RE = re.compile(r"^[A-Z]{2,6}\d{2,5}$")
EXAM_ID_RE = re.compile(r"^EX-\d{4}-\d+$")

FAILURE_RATE = float(os.getenv("FAILURE_RATE", "0.3"))
DELAY_SECONDS = float(os.getenv("BOOKING_DELAY_SECONDS", "0"))
LOG_FILE = os.getenv("BOOKING_LOG_FILE", "booking_service.log")

ROOMS = [
    {"room_id": "R-101", "capacity": 60},
    {"room_id": "R-201", "capacity": 150},
    {"room_id": "R-301", "capacity": 500},
]
BOOKINGS: list[dict] = []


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


def validate_booking_data(data: dict) -> list[str]:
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


@app.post("/bookings")
async def create_booking(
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
            "service": "room-booking",
            "request_id": request_id,
            "status": 422,
            "duration_ms": duration_ms,
            "reason": "invalid JSON body",
        })
        return JSONResponse(
            status_code=422,
            content=err_payload(request_id, "INVALID_JSON", "Request body must be valid JSON"),
        )

    errors = validate_booking_data(raw_body if isinstance(raw_body, dict) else {})
    if errors:
        duration_ms = round((time.perf_counter() - start_ts) * 1000, 2)
        write_log({
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "service": "room-booking",
            "request_id": request_id,
            "status": 422,
            "duration_ms": duration_ms,
            "reason": "validation_failed",
            "details": errors,
        })
        return JSONResponse(
            status_code=422,
            content=err_payload(request_id, "VALIDATION_ERROR", "Invalid booking request", errors),
        )

    if DELAY_SECONDS > 0:
        await asyncio.sleep(DELAY_SECONDS)

    if random.random() < FAILURE_RATE:
        duration_ms = round((time.perf_counter() - start_ts) * 1000, 2)
        write_log({
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "service": "room-booking",
            "request_id": request_id,
            "status": 500,
            "duration_ms": duration_ms,
            "reason": "simulated_transient_room_service_failure",
        })
        return JSONResponse(
            status_code=500,
            content=err_payload(request_id, "ROOM_SERVICE_ERROR", "Temporary room booking failure"),
        )

    students = raw_body["students"]
    day = raw_body["day"]
    start_hour = raw_body["start_hour"]
    end_hour = raw_body["end_hour"]

    for room in ROOMS:
        if room["capacity"] < students:
            continue
        overlap = any(
            b["room_id"] == room["room_id"]
            and b["day"] == day
            and not (end_hour <= b["start_hour"] or start_hour >= b["end_hour"])
            for b in BOOKINGS
        )
        if not overlap:
            booking = {
                "room_id": room["room_id"],
                "course_code": raw_body["course_code"],
                "exam_id": raw_body["exam_id"],
                "day": day,
                "start_hour": start_hour,
                "end_hour": end_hour,
                "students": students,
            }
            BOOKINGS.append(booking)
            duration_ms = round((time.perf_counter() - start_ts) * 1000, 2)
            write_log({
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "service": "room-booking",
                "request_id": request_id,
                "status": 201,
                "duration_ms": duration_ms,
                "room_id": room["room_id"],
            })
            return JSONResponse(status_code=201, content={"request_id": request_id, "booking": booking})

    duration_ms = round((time.perf_counter() - start_ts) * 1000, 2)
    write_log({
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "service": "room-booking",
        "request_id": request_id,
        "status": 409,
        "duration_ms": duration_ms,
        "reason": "no_room_available",
    })
    return JSONResponse(
        status_code=409,
        content=err_payload(request_id, "NO_ROOM_AVAILABLE", "No free room fits the requested time and capacity"),
    )