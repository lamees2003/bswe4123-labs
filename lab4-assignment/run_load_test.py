import json
import math
import os
from datetime import date, timedelta
import httpx

SCHEDULER_URL = "http://127.0.0.1:8000/exams"
SCHEDULER_LOG = os.getenv("SCHEDULER_LOG_FILE", "scheduler_service.log")
BOOKING_LOG = os.getenv("BOOKING_LOG_FILE", "booking_service.log")

for p in (SCHEDULER_LOG, BOOKING_LOG):
    if os.path.exists(p):
        os.remove(p)

durations_ms: list[float] = []

with httpx.Client(timeout=10.0) as client:
    for i in range(1, 51):
        day = (date.today() + timedelta(days=5 + (i // 10))).isoformat()
        start_hour = 9 + ((i - 1) % 5) * 2
        payload = {
            "course_code": "BSWE4123",
            "exam_id": f"EX-2026-{100 + i}",
            "day": day,
            "start_hour": start_hour,
            "end_hour": start_hour + 1,
            "students": 25 + (i % 40),
        }
        r = client.post(SCHEDULER_URL, json=payload)
        data = r.json()
        req_id = data.get("request_id")

        if os.path.exists(SCHEDULER_LOG):
            with open(SCHEDULER_LOG, "r", encoding="utf-8") as f:
                for line in f:
                    entry = json.loads(line)
                    if entry.get("request_id") == req_id and "duration_ms" in entry:
                        durations_ms.append(float(entry["duration_ms"]))


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = math.ceil((pct / 100.0) * len(s)) - 1
    k = max(0, min(k, len(s) - 1))
    return round(s[k], 2)


sched_entries: list[dict] = []
if os.path.exists(SCHEDULER_LOG):
    with open(SCHEDULER_LOG, "r", encoding="utf-8") as f:
        sched_entries = [json.loads(line) for line in f if line.strip()]

booking_entries: list[dict] = []
if os.path.exists(BOOKING_LOG):
    with open(BOOKING_LOG, "r", encoding="utf-8") as f:
        booking_entries = [json.loads(line) for line in f if line.strip()]

by_req: dict[str, list[dict]] = {}
for e in sched_entries:
    rid = e.get("request_id")
    if rid:
        by_req.setdefault(rid, []).append(e)

retried_success_ids: list[str] = []
for rid, evs in by_req.items():
    had_retry = any(ev.get("event") == "retry_scheduled" for ev in evs)
    succeeded = any(ev.get("status") == 201 for ev in evs)
    if had_retry and succeeded:
        retried_success_ids.append(rid)

print("Total requests sent: 50")
print(f"Succeeded only after a retry: {len(retried_success_ids)}")
print(f"POST /exams p50 (ms): {percentile(durations_ms, 50)}")
print(f"POST /exams p95 (ms): {percentile(durations_ms, 95)}")

if retried_success_ids:
    sample_id = retried_success_ids[0]
    print(f"\n--- Full trail for retried & succeeded request: {sample_id} ---")
    combined_trail = [e for e in sched_entries if e.get("request_id") == sample_id] + [
        e for e in booking_entries if e.get("request_id") == sample_id
    ]
    for item in combined_trail:
        print(json.dumps(item, ensure_ascii=False))