FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
COPY migrations ./migrations
COPY scripts/start_server.py ./scripts/start_server.py
COPY artifacts/pm-assistant ./artifacts/pm-assistant
COPY docs/pm-ai/reports ./docs/pm-ai/reports

EXPOSE 5000
RUN useradd --create-home fitclub && mkdir -p /data && chown fitclub:fitclub /data
USER fitclub
CMD ["python", "scripts/start_server.py"]
