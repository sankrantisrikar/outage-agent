# NOT built or run in the build environment (no Docker daemon there). Unverified.
FROM python:3.13-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir fastapi uvicorn pydantic anthropic websockets
COPY app ./app
COPY config ./config
ENV DB_PATH=/data/support.db STT_BACKEND=simulated TTS_BACKEND=simulated BRAIN=offline
VOLUME /data
EXPOSE 8000
# One worker on purpose: call sessions live in process memory.
CMD ["uvicorn", "app.server:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
