# syntax=docker/dockerfile:1
# Windchill Assistant chatbot (Flask + Gunicorn)
FROM python:3.12-slim
ARG APP_VERSION=dev

LABEL org.opencontainers.image.title="Windchill Assistant chatbot" \
      org.opencontainers.image.description="Flask chatbot for Windchill assistance" \
      org.opencontainers.image.vendor="Philips" \
      org.opencontainers.image.version="${APP_VERSION}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    KB_DIR=/app/kb \
    LOG_DIR=/app/logs \
    APP_PORT=5000

# Trust the internal Philips CODE1 CA used by the dmrscreening Windchill proxy.
# truststore (used by the app) reads the OS store, so the CAs go into /etc/ssl/certs.
COPY docker/certs/*.crt /usr/local/share/ca-certificates/
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && update-ca-certificates \
    && rm -rf /var/lib/apt/lists/*
ENV REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

# Application code, templates, static assets, SOP documents and pre-parsed data
COPY app.py document_parser.py knowledge_base.py matcher.py ollama_client.py ./
COPY src/ ./src/
COPY templates/ ./templates/
COPY static/ ./static/
COPY data/ ./data/
COPY ["SOP for PDM workflow.docx", "Technical classification data element reference table guideline (2) (2).docx", "./"]

# Windchill training material (videos/zip excluded via .dockerignore)
COPY ["OneDrive_1_6-16-2026 (1)/", "/app/kb/"]

# Pre-build the training-material search index so the container starts ready.
RUN python -c "from knowledge_base import KB; KB.build(force=True)" \
    && rm -rf /app/logs/*

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/logs /app/data/kb_images \
    && chown -R appuser:appuser /app/logs /app/data
USER appuser

EXPOSE 5000

HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"APP_PORT\",\"5000\")}/api/kb/status', timeout=8)" || exit 1

# Long timeout: the Ollama fallback can take up to OLLAMA_TIMEOUT seconds.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${APP_PORT} --workers ${GUNICORN_WORKERS:-2} --threads ${GUNICORN_THREADS:-4} --timeout ${GUNICORN_TIMEOUT:-180} --access-logfile - app:app"]
