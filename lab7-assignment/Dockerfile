FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd --create-home --shell /bin/bash appuser

COPY --chown=appuser:appuser room_booking ./room_booking
COPY --chown=appuser:appuser exam_scheduler ./exam_scheduler
COPY --chown=appuser:appuser consumers ./consumers

USER appuser
