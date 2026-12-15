import argparse
import csv
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
import requests

SCHEDULER_URL = os.getenv("SCHEDULER_URL", "http://127.0.0.1:8002")
LOG_FILE = "client.log"


def log_json(event: str, **fields):
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "service": "exams_client",
        "event": event,
        **fields,
    }
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def validate_exam_row(row: dict) -> list[str]:
    problems = []
    for field in ("exam_id", "course", "room_id", "slot"):
        if not row.get(field) or not str(row[field]).strip():
            problems.append(f"missing or empty '{field}'")
    return problems


def post_with_retries(url: str, payload: dict, idempotency_key: str | None, retries: int = 2, timeout: float = 2.0, extra_headers: dict | None = None):
    """
    يرسل POST بمفتاح واحد لكل عملية، ويعيد المحاولة بنفس المفتاح فقط إذا كان المفتاح موجوداً.
    """
    start_total = time.perf_counter()
    max_attempts = (1 + retries) if idempotency_key else 1
    last_req_id = str(uuid.uuid4())

    for attempt in range(1, max_attempts + 1):
        req_id = str(uuid.uuid4())
        last_req_id = req_id
        headers = {"X-Request-Id": req_id}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        if extra_headers:
            headers.update(extra_headers)

        attempt_start = time.perf_counter()
        try:
            resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
            attempt_ms = round((time.perf_counter() - attempt_start) * 1000, 3)
            total_ms = round((time.perf_counter() - start_total) * 1000, 3)
            log_json(
                "http_post_response",
                request_id=req_id,
                idempotency_key=idempotency_key,
                attempt=attempt,
                status_code=resp.status_code,
                attempt_ms=attempt_ms,
                duration_ms=total_ms,
            )
            return resp, req_id, total_ms
        except requests.Timeout:
            attempt_ms = round((time.perf_counter() - attempt_start) * 1000, 3)
            log_json(
                "http_post_timeout",
                request_id=req_id,
                idempotency_key=idempotency_key,
                attempt=attempt,
                attempt_ms=attempt_ms,
            )
        except requests.RequestException as exc:
            attempt_ms = round((time.perf_counter() - attempt_start) * 1000, 3)
            log_json(
                "http_post_error",
                request_id=req_id,
                idempotency_key=idempotency_key,
                attempt=attempt,
                error=str(exc),
                attempt_ms=attempt_ms,
            )

    total_ms = round((time.perf_counter() - start_total) * 1000, 3)
    log_json("http_post_unknown", request_id=last_req_id, idempotency_key=idempotency_key, duration_ms=total_ms)
    return None, last_req_id, total_ms


def cmd_rooms(_args):
    req_id = str(uuid.uuid4())
    start = time.perf_counter()
    try:
        resp = requests.get(f"{SCHEDULER_URL}/rooms", headers={"X-Request-Id": req_id}, timeout=3.0)
        duration_ms = round((time.perf_counter() - start) * 1000, 3)
        if resp.status_code == 200:
            rooms = resp.json().get("rooms", [])
            log_json("cmd_rooms_ok", request_id=req_id, count=len(rooms), duration_ms=duration_ms)
            for r in rooms:
                print(f"[request_id={req_id}] Room {r['room_id']}: {r['name']} (capacity={r['capacity']})")
        else:
            log_json("cmd_rooms_error", request_id=req_id, status_code=resp.status_code, duration_ms=duration_ms)
            print(f"[request_id={req_id}] ERROR ({resp.status_code}): {resp.text}")
    except requests.RequestException:
        duration_ms = round((time.perf_counter() - start) * 1000, 3)
        log_json("cmd_rooms_unknown", request_id=req_id, duration_ms=duration_ms)
        print(f"[request_id={req_id}] unknown (no answer arrived)")


def schedule_single_exam(row: dict, idem_key: str, retries: int = 2, drop_first: bool = False) -> str:
    problems = validate_exam_row(row)
    if problems:
        req_id = str(uuid.uuid4())
        msg = "; ".join(problems)
        log_json("validation_failed", request_id=req_id, exam_id=row.get("exam_id", ""), problems=problems)
        print(f"[request_id={req_id}] VALIDATION_ERROR exam={row.get('exam_id', '?')}: {msg}")
        return "rejected"

    payload = {
        "exam_id": row["exam_id"].strip(),
        "course": row["course"].strip(),
        "room_id": row["room_id"].strip(),
        "slot": row["slot"].strip(),
    }
    extra_headers = {"X-Simulate-Drop-First": "1"} if drop_first else None
    resp, req_id, duration_ms = post_with_retries(
        f"{SCHEDULER_URL}/exams",
        payload=payload,
        idempotency_key=idem_key,
        retries=retries,
        timeout=2.0,
        extra_headers=extra_headers,
    )

    if resp is None:
        print(f"[request_id={req_id}] exam={payload['exam_id']} -> unknown (no answer arrived)")
        return "unknown"

    if resp.status_code == 200:
        data = resp.json()
        status = data.get("idempotency_status", "new")
        bk_id = data["exam"]["booking_id"]
        log_json("exam_result", request_id=req_id, exam_id=payload["exam_id"], status=status, booking_id=bk_id, duration_ms=duration_ms)
        print(f"[request_id={req_id}] OK ({status}) exam={payload['exam_id']} room={payload['room_id']} slot={payload['slot']} booking={bk_id}")
        return status
    else:
        try:
            detail = resp.json().get("detail", resp.text)
        except Exception:
            detail = resp.text
        log_json("exam_rejected", request_id=req_id, exam_id=payload["exam_id"], status_code=resp.status_code, detail=detail, duration_ms=duration_ms)
        print(f"[request_id={req_id}] REJECTED ({resp.status_code}) exam={payload['exam_id']}: {detail}")
        return "rejected"


def cmd_schedule(args):
    row = {
        "exam_id": args.exam_id,
        "course": args.course,
        "room_id": args.room_id,
        "slot": args.slot,
    }
    idem_key = args.key or f"exam-{args.exam_id.strip()}"
    schedule_single_exam(row, idem_key=idem_key, retries=args.retries, drop_first=args.drop_first)


def cmd_show(args):
    req_id = str(uuid.uuid4())
    start = time.perf_counter()
    try:
        resp = requests.get(f"{SCHEDULER_URL}/exams/{args.exam_id}", headers={"X-Request-Id": req_id}, timeout=3.0)
        duration_ms = round((time.perf_counter() - start) * 1000, 3)
        if resp.status_code == 200:
            ex = resp.json()["exam"]
            log_json("cmd_show_ok", request_id=req_id, exam_id=args.exam_id, duration_ms=duration_ms)
            print(f"[request_id={req_id}] Exam {ex['exam_id']} ({ex['course']}): room={ex['room_id']} slot={ex['slot']} booking={ex['booking_id']}")
        elif resp.status_code == 404:
            log_json("cmd_show_not_found", request_id=req_id, exam_id=args.exam_id, duration_ms=duration_ms)
            print(f"[request_id={req_id}] NOT_FOUND exam={args.exam_id}")
        else:
            log_json("cmd_show_error", request_id=req_id, status_code=resp.status_code, duration_ms=duration_ms)
            print(f"[request_id={req_id}] ERROR ({resp.status_code}): {resp.text}")
    except requests.RequestException:
        duration_ms = round((time.perf_counter() - start) * 1000, 3)
        log_json("cmd_show_unknown", request_id=req_id, exam_id=args.exam_id, duration_ms=duration_ms)
        print(f"[request_id={req_id}] unknown (no answer arrived)")


def cmd_schedule_batch(args):
    counts = {"new": 0, "replayed": 0, "rejected": 0, "unknown": 0}
    with open(args.csv_file, mode="r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    if args.limit:
        rows = rows[: args.limit]

    for row in rows:
        exam_id = (row.get("exam_id") or "").strip()
        idem_key = f"batch-exam-{exam_id}" if exam_id else f"batch-invalid-{uuid.uuid4()}"
        outcome = schedule_single_exam(row, idem_key=idem_key, retries=args.retries, drop_first=args.drop_first)
        counts[outcome] = counts.get(outcome, 0) + 1

    print("\n--- Batch Summary ---")
    print(f"new={counts['new']}, replayed={counts['replayed']}, rejected={counts['rejected']}, unknown={counts['unknown']}")
    log_json("batch_summary", **counts)


def main():
    parser = argparse.ArgumentParser(description="Safe CLI Client for Exams Office")
    sub = parser.add_subparsers(dest="command", required=True)

    p_rooms = sub.add_parser("rooms", help="List available rooms")
    p_rooms.set_defaults(func=cmd_rooms)

    p_sched = sub.add_parser("schedule", help="Schedule a single exam")
    p_sched.add_argument("--exam-id", required=True)
    p_sched.add_argument("--course", required=True)
    p_sched.add_argument("--room-id", required=True)
    p_sched.add_argument("--slot", required=True)
    p_sched.add_argument("--key", default=None)
    p_sched.add_argument("--retries", type=int, default=2)
    p_sched.add_argument("--drop-first", action="store_true")
    p_sched.set_defaults(func=cmd_schedule)

    p_show = sub.add_parser("show", help="Show booking of one exam")
    p_show.add_argument("exam_id")
    p_show.set_defaults(func=cmd_show)

    p_batch = sub.add_parser("schedule-batch", help="Schedule a CSV file of exams")
    p_batch.add_argument("csv_file")
    p_batch.add_argument("--retries", type=int, default=2)
    p_batch.add_argument("--drop-first", action="store_true")
    p_batch.add_argument("--limit", type=int, default=None, help="Stop after N rows to simulate partial run")
    p_batch.set_defaults(func=cmd_schedule_batch)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
