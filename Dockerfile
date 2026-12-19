FROM node:22-alpine AS frontend-builder

WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN ./node_modules/.bin/tsc --noEmit && ./node_modules/.bin/vite build

ARG PYTHON_IMAGE=python:3.15-slim
FROM ${PYTHON_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/backend:/app

WORKDIR /app

COPY backend/requirements.txt backend/requirements.txt
COPY analyzer/requirements.txt analyzer/requirements.txt

RUN pip install --upgrade pip \
    && pip install -r backend/requirements.txt -r analyzer/requirements.txt

COPY backend backend
COPY analyzer analyzer
COPY --from=frontend-builder /build/dist frontend/dist
COPY frontend/preview.html frontend/preview.js frontend/learning.json frontend/learning-initial.json frontend/

RUN useradd --create-home --uid 10001 rankmemory \
    && chown -R rankmemory:rankmemory /app

USER rankmemory
WORKDIR /app/backend

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/health', timeout=3)"

CMD ["python", "-B", "/app/backend/start.py"]
