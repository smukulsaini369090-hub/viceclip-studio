# Parameterized GPU (CUDA 12.4) or CPU image:
#   GPU (default): docker build -f backend/Dockerfile .
#   CPU-only VM:   docker build -f backend/Dockerfile --build-arg BASE_IMAGE=python:3.12-slim --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cpu .
ARG BASE_IMAGE=nvidia/cuda:12.4.1-runtime-ubuntu22.04
FROM ${BASE_IMAGE}

ARG TORCH_INDEX=https://download.pytorch.org/whl/cu124
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/backend \
    WORKSPACE_DIR=/app \
    CACHE_DIR=/data/cache \
    OUTPUT_DIR=/data/output \
    ASSETS_DIR=/app/assets \
    WORKER_MODE=cloud

RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 python3-pip python3-venv python3-dev \
    ffmpeg nodejs curl ca-certificates \
    libgl1 libglib2.0-0 libsndfile1 libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && ln -sf /usr/bin/python3 /usr/bin/python

WORKDIR /app

COPY backend/requirements.txt /app/backend/requirements.txt
RUN python3 -m pip install --no-cache-dir --upgrade pip setuptools wheel \
    && python3 -m pip install --no-cache-dir torch torchvision torchaudio --index-url ${TORCH_INDEX} \
    && python3 -m pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend /app/backend
RUN mkdir -p /app/assets/music /app/assets/sfx /data/cache /data/output/clips /data/output/covers \
    && python3 /app/backend/scripts/generate_default_assets.py \
    && groupadd --system --gid 10001 appuser \
    && useradd --system --uid 10001 --gid appuser --home-dir /app --shell /usr/sbin/nologin appuser \
    && chown -R appuser:appuser /app /data

USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:${PORT:-8000}/api/health || exit 1

CMD ["sh", "-c", "uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port ${PORT:-8000}"]
