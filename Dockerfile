# One image per service (baseline §14): multi-stage, pinned base, non-root.
# B00 has one empty service; per-service images arrive with the service bricks.
ARG PYTHON_IMAGE=python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df

FROM ghcr.io/astral-sh/uv:0.13.9 AS uv

FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

FROM ${PYTHON_IMAGE}
# B11 decision 3: poppler's pdftotext reads the NTA papers' text layer, as the reference
# parser does. Installed from the pinned base's Debian release (bookworm, poppler 22.12).
RUN apt-get update \
    && apt-get install -y --no-install-recommends poppler-utils \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PORT=8080
USER 10001
EXPOSE 8080
# Cloud Run sets PORT; exec keeps uvicorn as PID 1 so it receives SIGTERM.
# Access logs are off: Cloud Run logs every request, and spans carry the detail (§10).
CMD ["sh", "-c", "exec uvicorn --factory kshitij.main:create_app --host 0.0.0.0 --port ${PORT} --no-access-log"]
