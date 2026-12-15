FROM python:3.14.10-slim@sha256:3cabfd7d7aaf394e6040e79fa1eec6ca1c52b74ed9188650472695d9a9326999
RUN pip install --no-cache-dir uv==0.13.6
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
COPY backend/src ./src
RUN uv sync --frozen --no-dev --no-cache
COPY backend/alembic.ini ./alembic.ini
COPY backend/migrations ./migrations
# Runtime пишет только в закрытый локальный каталог под непривилегированным UID/GID.
ARG RUNTIME_UID=65532
ARG RUNTIME_GID=65532
RUN mkdir -p /app/.local/reports-stage /app/.local/stage-events \
    && chown -R "${RUNTIME_UID}:${RUNTIME_GID}" /app/.local \
    && chmod 700 /app/.local/reports-stage /app/.local/stage-events
ENV PEAKFLOW_RUNTIME=development
USER ${RUNTIME_UID}:${RUNTIME_GID}
CMD ["/app/.venv/bin/uvicorn", "peakflow.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers"]
