from fastapi import FastAPI
from pydantic import BaseModel

from messaging import publish_exam_scheduled

app = FastAPI(title="Exam Scheduler - Lab 6")


class ExamRequest(BaseModel):
    exam_id: str
    course: str
    date: str


@app.post("/exams")
def schedule_exam(exam: ExamRequest):
    exam_data = exam.model_dump()
    message_id = publish_exam_scheduled(exam_data)
    return {
        "status": "scheduled",
        "exam": exam_data,
        "event_published": message_id is not None,
        "message_id": message_id,
    }