# Transcript mode only. The speech models are not in the image.
FROM python:3.13-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY config ./config
COPY console ./console
RUN useradd --system agent && mkdir /data && chown agent /data
USER agent
ENV DB_PATH=/data/support.db
VOLUME /data
EXPOSE 8000
# One worker on purpose: call sessions live in process memory.
CMD ["uvicorn", "app.server:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
