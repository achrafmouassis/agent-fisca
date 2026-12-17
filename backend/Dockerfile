FROM python:3.12-slim

WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-fra \
    && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ .
COPY corpus/manifest.json /corpus/manifest.json
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && (python -m app.ingest &) ; exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
