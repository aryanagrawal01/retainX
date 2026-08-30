# syntax=docker/dockerfile:1
# Multi-stage build: dependencies compiled in the builder, slim runtime layer,
# non-root user (ARCHITECTURE.md section 19.1).

FROM python:3.12-slim AS builder
WORKDIR /build
COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir .

FROM python:3.12-slim AS runtime
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH"
RUN useradd --create-home --uid 1000 retainx
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
# alembic.ini + src are needed at runtime for migrations (script_location
# resolves relative to alembic.ini via %(here)s).
COPY alembic.ini ./alembic.ini
COPY src ./src
COPY ui ./ui
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh && chown -R retainx:retainx /app
USER retainx
# Documentation only -- the platform injects $PORT and entrypoint.sh binds it.
# 8501 is the Streamlit default, 8000 the API's (see RETAINX_PROCESS).
EXPOSE 8501 8000
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD ["python", "-m", "retainx.observability.healthcheck"]
ENTRYPOINT ["/entrypoint.sh"]
