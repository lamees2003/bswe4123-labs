import json
import time
import uuid
from datetime import datetime, timezone
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

app = FastAPI(title="Room Booking Service")

LOG_FILE = "booking_service.log"

ROOMS = [
    {"room_id": "R101", "name": "Hall A", "capacity": 50},
    {"room_id": "R102", "name": "Hall B", "capacity": 40},
    {"room_id": "R201", "name": "Lab 1", "capacity": 30},
    {"room_id": "R202", "name": "Auditorium", "capacity": 120},
]

# المفتاح: (room_id, slot) -> تفاصيل الحجز
BOOKINGS = {}


def log_json(event: str, **fields):
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "service": "booking_service",
        "event": event,
        **fields,
    }
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


class BookingRequest(BaseModel):
    exam_id: str
    room_id: str
    slot: str


@app.get("/rooms")
def list_rooms(request: Request):
    req_id = request.headers.get("X-Request-Id", str(uuid.uuid4()))
    log_json("list_rooms", request_id=req_id, count=len(ROOMS))
    return {"request_id": req_id, "rooms": ROOMS}


@app.post("/bookings")
def create_booking(payload: BookingRequest, request: Request):
    start = time.perf_counter()
    req_id = request.headers.get("X-Request-Id", str(uuid.uuid4()))

    valid_room_ids = {r["room_id"] for r in ROOMS}
    if payload.room_id not in valid_room_ids:
        duration_ms = round((time.perf_counter() - start) * 1000, 3)
        log_json("booking_rejected", request_id=req_id, exam_id=payload.exam_id, reason="unknown_room", duration_ms=duration_ms)
        raise HTTPException(status_code=400, detail=f"Unknown room_id: {payload.room_id}")

    key = (payload.room_id, payload.slot)
    if key in BOOKINGS:
        existing = BOOKINGS[key]
        duration_ms = round((time.perf_counter() - start) * 1000, 3)
        log_json("booking_conflict", request_id=req_id, exam_id=payload.exam_id, room_id=payload.room_id, slot=payload.slot, duration_ms=duration_ms)
        raise HTTPException(status_code=409, detail=f"Room {payload.room_id} already booked at {payload.slot} for {existing['exam_id']}")

    booking = {
        "booking_id": f"BK-{uuid.uuid4().hex[:8]}",
        "exam_id": payload.exam_id,
        "room_id": payload.room_id,
        "slot": payload.slot,
    }
    BOOKINGS[key] = booking
    duration_ms = round((time.perf_counter() - start) * 1000, 3)
    log_json("booking_created", request_id=req_id, exam_id=payload.exam_id, booking_id=booking["booking_id"], duration_ms=duration_ms)
    return {"request_id": req_id, "booking": booking}


@app.get("/bookings")
def list_bookings():
    return {"bookings": list(BOOKINGS.values())}
