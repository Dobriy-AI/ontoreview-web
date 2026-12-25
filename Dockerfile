FROM python:3.12-slim-bookworm AS builder
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv==0.13.10
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable
COPY scripts/install-quality-runtime.py /app/install-quality-runtime.py
RUN python /app/install-quality-runtime.py /opt/quality
COPY scripts/install-nli.py /app/install-nli.py
RUN .venv/bin/python /app/install-nli.py /opt/quality/nli
# Extract the pinned vocabulary snapshot once. Runtime containers have a read-only home.
RUN DO_NOT_TRACK=1 ONTOREVIEW_TELEMETRY=off ONTOREVIEW_BUNDLE_DIR=/opt/quality/terms \
    .venv/bin/python -c 'from ontoreview.quality_checks.iri import bundled_db; bundled_db().chmod(0o444)'

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 openjdk-17-jre-headless && rm -rf /var/lib/apt/lists/*
RUN groupadd --gid 10001 ontoreview && useradd --uid 10001 --gid 10001 --no-create-home ontoreview
COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /opt/quality /opt/quality
ENV ONTOREVIEW_BUNDLE_DIR=/opt/quality/terms
ENV PATH="/app/.venv/bin:/opt/quality:$PATH" NLTK_DATA=/opt/quality/nltk_data PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DO_NOT_TRACK=1 ONTOREVIEW_TELEMETRY=off
USER 10001:10001
WORKDIR /app
EXPOSE 8080
CMD ["ontoreview-web", "serve", "--host", "0.0.0.0", "--port", "8080"]
