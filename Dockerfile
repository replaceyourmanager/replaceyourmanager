FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY rym_api ./rym_api
COPY agents ./agents
COPY site ./site

RUN useradd --create-home --uid 10001 rym && mkdir -p /data && chown rym /data
ENV RYM_DATA_DIR=/data
VOLUME ["/data"]
USER rym

EXPOSE 8000
# One worker on purpose: rate buckets and provider admission slots are in memory.
# Daily call accounting and generation state are persisted in SQLite.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "8", "--timeout", "30", "rym_api.app:create_app()"]
