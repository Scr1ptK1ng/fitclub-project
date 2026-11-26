FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
COPY artifacts/pm-assistant ./artifacts/pm-assistant
COPY docs/pm-ai/reports ./docs/pm-ai/reports

EXPOSE 5000
CMD ["python", "-m", "flask", "--app", "fitclub", "run", "--host", "0.0.0.0", "--port", "5000"]
