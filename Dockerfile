# One image for the API (Cloud Run service) and the ingest (Cloud Run job).
FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .
CMD ["sh", "-c", "uvicorn energy_pipeline.api:app --host 0.0.0.0 --port ${PORT:-8080}"]
