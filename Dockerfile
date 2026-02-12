# Jira Chat Assistant - production image
FROM python:3.12-slim

WORKDIR /app

# Install deps (sentence-transformers may need build tools for some wheels)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY scripts/ ./scripts/

# Persist ChromaDB data outside container
ENV CHROMA_PERSIST_DIR=/data/chroma

# Non-root user; create data dir for ChromaDB
RUN useradd -m -u 1000 appuser \
    && mkdir -p /data/chroma \
    && chown -R appuser /app /data
USER appuser

EXPOSE 8080

# Run with uvicorn (single worker for Cloud Run; scale via instances)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
