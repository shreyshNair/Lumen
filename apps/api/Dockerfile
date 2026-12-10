# Lumen API. Build from the repo root:
#   docker build -f apps/api/Dockerfile -t lumen-api .
#   docker run -p 8000:8000 -v lumen-data:/data -e GROQ_API_KEY=... lumen-api
# All state (market snapshot, LLM cache, saved feed items, rate limits) lives on the /data volume.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000 \
    LUMEN_DATA_DIR=/data/raw \
    LUMEN_CACHE_DB=/data/llm_cache.sqlite \
    LUMEN_STATE_DB=/data/state.sqlite

WORKDIR /app
COPY packages/engine packages/engine
COPY apps/api/requirements.txt apps/api/requirements.txt
RUN pip install -r apps/api/requirements.txt

COPY apps/api apps/api
COPY outputs outputs
COPY evals evals

# Run as an unprivileged user that owns the data volume.
RUN useradd --create-home --uid 10001 lumen && mkdir -p /data && chown -R lumen:lumen /data /app
USER lumen
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health', timeout=4)"

# One worker on purpose: the desk lives in process memory (state is replayed from SQLite on start).
# --proxy-headers makes the rate limit see real client IPs behind the host's load balancer.
CMD ["sh", "-c", "exec uvicorn apps.api.main:app --host 0.0.0.0 --port ${PORT} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
