# Mustafa AI Virtual Company — single-container enterprise image.
# Stage 1 builds the 3D frontend; stage 2 serves API + built frontend.
FROM node:20-alpine AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# 3D assets are served from the repo-level assets folder via vite config.
COPY assets/ /build/assets/
RUN npm run build

FROM python:3.13-slim AS runtime
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATABASE_URL=sqlite:////data/company.db
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt \
    && useradd --create-home --uid 10001 company \
    && mkdir -p /data /app/backend/workspace \
    && chown -R company:company /data /app
COPY backend/ backend/
COPY --from=frontend /build/frontend/dist frontend/dist
COPY assets/ assets/
USER company
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/ready', timeout=4)"
CMD ["python", "-m", "uvicorn", "app.main:app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8000"]
