import hashlib
import json
import os
import time
import uuid
from datetime import datetime, timezone
import requests
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

app = FastAPI(title="Exam Scheduler Service")

BOOKING_URL = os.getenv("BOOKING_URL", "http://127.0.0.1:8001")
LOG_FILE = "scheduler_service.log"

# تخزين الامتحانات المجدولة: exam_id -> exam record
EXAMS = {}

# تخزين مفاتيح عدم التكرار: idempotency_key -> {"body_hash": str, "status_code": int, "response": dict}
IDEMPOTENCY_STORE = {}

# لتتبع الطلبات التي أُسقط ردها الأول أثناء المحاكاة
DROPPED_ONCE_KEYS = set()


def log_json(event: str, **fields):
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "service": "scheduler_service",
        "event": event,
        **fields,
    }
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


class ExamRequest(BaseModel):
    exam_id: str
    course: str
    room_id: str
    slot: str


def hash_body(payload: ExamRequest) -> str:
    canonical = json.dumps(payload.model_dump(), sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@app.get("/rooms")
def get_rooms(request: Request):
    req_id = request.headers.get("X-Request-Id", str(uuid.uuid4()))
    resp = requests.get(f"{BOOKING_URL}/rooms", headers={"X-Request-Id": req_id}, timeout=5)
    resp.raise_for_status()
    return resp.json()


@app.get("/exams/{exam_id}")
def show_exam(exam_id: str, request: Request):
    req_id = request.headers.get("X-Request-Id", str(uuid.uuid4()))
    if exam_id not in EXAMS:
        log_json("exam_not_found", request_id=req_id, exam_id=exam_id)
        raise HTTPException(status_code=404, detail=f"Exam {exam_id} not found")
    log_json("exam_shown", request_id=req_id, exam_id=exam_id)
    return {"request_id": req_id, "exam": EXAMS[exam_id]}


@app.get("/exams")
def list_all_exams():
    return {"exams": list(EXAMS.values())}


@app.post("/exams")
def schedule_exam(payload: ExamRequest, request: Request, response: Response):
    start = time.perf_counter()
    req_id = request.headers.get("X-Request-Id", str(uuid.uuid4()))
    idem_key = request.headers.get("Idempotency-Key")
    drop_first = (
        os.getenv("DROP_FIRST_REPLY", "0") == "1"
        or request.headers.get("X-Simulate-Drop-First") == "1"
    )

    # التحقق الأساسي من الحقول
    if not payload.exam_id.strip() or not payload.course.strip() or not payload.room_id.strip() or not payload.slot.strip():
        duration_ms = round((time.perf_counter() - start) * 1000, 3)
        log_json("exam_rejected", request_id=req_id, exam_id=payload.exam_id, reason="validation_empty_field", duration_ms=duration_ms)
        raise HTTPException(status_code=400, detail="Validation error: all fields (exam_id, course, room_id, slot) are required")

    body_digest = hash_body(payload)

    # التحقق من Idempotency-Key
    if idem_key and idem_key in IDEMPOTENCY_STORE:
        record = IDEMPOTENCY_STORE[idem_key]
        if record["body_hash"] != body_digest:
            duration_ms = round((time.perf_counter() - start) * 1000, 3)
            log_json("idempotency_mismatch", request_id=req_id, idempotency_key=idem_key, exam_id=payload.exam_id, duration_ms=duration_ms)
            raise HTTPException(status_code=422, detail="Idempotency-Key reused with different request body")

        duration_ms = round((time.perf_counter() - start) * 1000, 3)
        replayed_body = dict(record["response"])
        replayed_body["request_id"] = req_id
        replayed_body["idempotency_status"] = "replayed"
        log_json("exam_replayed", request_id=req_id, idempotency_key=idem_key, exam_id=payload.exam_id, duration_ms=duration_ms)
        response.status_code = record["status_code"]
        return replayed_body

    # التواصل مع خدمة حجز القاعات
    try:
        bk_resp = requests.post(
            f"{BOOKING_URL}/bookings",
            json={"exam_id": payload.exam_id, "room_id": payload.room_id, "slot": payload.slot},
            headers={"X-Request-Id": req_id},
            timeout=5,
        )
    except requests.RequestException as exc:
        duration_ms = round((time.perf_counter() - start) * 1000, 3)
        log_json("booking_service_error", request_id=req_id, exam_id=payload.exam_id, error=str(exc), duration_ms=duration_ms)
        raise HTTPException(status_code=502, detail="Booking service unavailable")

    if bk_resp.status_code >= 400:
        detail = bk_resp.json().get("detail", "Booking failed")
        duration_ms = round((time.perf_counter() - start) * 1000, 3)
        log_json("exam_rejected", request_id=req_id, exam_id=payload.exam_id, reason=detail, duration_ms=duration_ms)
        if idem_key:
            IDEMPOTENCY_STORE[idem_key] = {
                "body_hash": body_digest,
                "status_code": bk_resp.status_code,
                "response": {"detail": detail, "idempotency_status": "rejected"},
            }
        raise HTTPException(status_code=bk_resp.status_code, detail=detail)

    booking_data = bk_resp.json()["booking"]
    exam_record = {
        "exam_id": payload.exam_id,
        "course": payload.course,
        "room_id": payload.room_id,
        "slot": payload.slot,
        "booking_id": booking_data["booking_id"],
    }
    EXAMS[payload.exam_id] = exam_record

    result = {
        "request_id": req_id,
        "idempotency_status": "new",
        "exam": exam_record,
    }

    if idem_key:
        IDEMPOTENCY_STORE[idem_key] = {
            "body_hash": body_digest,
            "status_code": 200,
            "response": result,
        }

    duration_ms = round((time.perf_counter() - start) * 1000, 3)
    log_json("exam_scheduled", request_id=req_id, idempotency_key=idem_key, exam_id=payload.exam_id, booking_id=booking_data["booking_id"], duration_ms=duration_ms)

    # محاكاة فقدان الرد الأول بعد إتمام الحجز فعلياً في الخادم
    if drop_first and idem_key and idem_key not in DROPPED_ONCE_KEYS:
        DROPPED_ONCE_KEYS.add(idem_key)
        log_json("first_reply_dropped", request_id=req_id, idempotency_key=idem_key, exam_id=payload.exam_id)
        # تأخير أطول من مهلة العميل لمحاكاة ضياع الرد على الشبكة
        time.sleep(3.5)

    return result
