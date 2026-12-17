# Dockerfile using pip and requirements.txt (see Dockerfile.uv for the uv build)
FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    FORWARDED_ALLOW_IPS="*"
# FORWARDED_ALLOW_IPS lets uvicorn trust X-Forwarded-Proto from the reverse
# proxy (e.g. Cloudflare Tunnel), so links the app builds use https.

# Copy dependency files first (for better layer caching)
COPY requirements.txt .

# Install Python dependencies (all have prebuilt wheels, so no compiler is needed)
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code (pyproject.toml provides the version shown in the footer)
COPY pyproject.toml ./
COPY app ./app
COPY templates ./templates
COPY static ./static

# Create data directory (will be mounted as volume in production)
RUN mkdir -p /app/data

# Port the app listens on (override with -e PORT=...; keep the ports mapping in sync)
ENV PORT=8001
EXPOSE 8001

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:${PORT:-8001}/health', timeout=5)" || exit 1

# Run application
# `exec` makes uvicorn PID 1, so `docker stop` shuts the app and the Telegram
# bot down cleanly instead of killing them after 10 seconds.
# LOG_LEVEL environment variable controls logging (default: info)
# Set LOG_LEVEL=error to disable access logs in production
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8001} --log-level ${LOG_LEVEL:-info}"]
