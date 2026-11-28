FROM python:3.12-slim-bookworm AS builder
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv==0.13.10
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.12-slim-bookworm
RUN groupadd --gid 10001 ontoreview && useradd --uid 10001 --gid 10001 --no-create-home ontoreview
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DO_NOT_TRACK=1 ONTOREVIEW_TELEMETRY=off
USER 10001:10001
WORKDIR /app
EXPOSE 8080
CMD ["ontoreview-web", "serve", "--host", "0.0.0.0", "--port", "8080"]
