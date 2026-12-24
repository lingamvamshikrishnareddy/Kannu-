FROM node:22-alpine AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY shared /src/shared
COPY web ./
RUN npm run build

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app/server
COPY server/pyproject.toml ./
RUN mkdir app && touch app/__init__.py && pip install --no-cache-dir . && pip uninstall -y pehrio-server && rm -r app
COPY server ./
COPY agent /app/agent
COPY --from=web /src/web/dist /app/web
RUN useradd --system --create-home pehrio && install -d -o pehrio /data
USER pehrio
ENV PEHRIO_ENVIRONMENT=production PEHRIO_DATA_DIR=/data PEHRIO_STATIC_DIR=/app/web PEHRIO_AGENT_SOURCE_DIR=/app/agent
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]
# One worker on purpose: live connections are held in memory. See docs/ARCHITECTURE.md.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --no-server-header"]
