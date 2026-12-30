from fastapi import FastAPI, Response, status

app = FastAPI(title="Room Booking Service")
bookings = {}

@app.get("/health/live")
def health_live():
    return {"status": "alive"}

@app.get("/health/ready")
def health_ready(response: Response):
    response.status_code = status.HTTP_200_OK
    return {"status": "ready", "bookings_count": len(bookings)}

@app.post("/bookings/{exam_id}")
def book_room(exam_id: str, room: str = "Hall-A"):
    bookings[exam_id] = room
    return {"exam_id": exam_id, "room": room, "status": "booked"}

# rebuild check
