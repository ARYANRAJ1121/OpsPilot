# OpsPilot production image.
#
# Two stages: build a wheel, then install it into a slim runtime that runs as
# a non-root user. Durable state (LangGraph checkpoints, approval queue,
# traces) lives on the /data volume so pending approvals survive restarts.
#
# Run a single worker: the SQLite checkpointer, JSON approval queue and Slack
# Socket Mode connection are per-process.

FROM python:3.11-slim AS build
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY opspilot ./opspilot
RUN pip wheel --no-cache-dir --wheel-dir /wheels .

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OPSPILOT_CHECKPOINT_BACKEND=sqlite \
    OPSPILOT_TRACE_DIR=/data/trace_store \
    OPSPILOT_CHECKPOINT_PATH=/data/trace_store/checkpoints.sqlite \
    OPSPILOT_APPROVAL_QUEUE_PATH=/data/trace_store/pending_approvals.json \
    OPSPILOT_RAG_DATA_DIR=/app/data

RUN useradd --system --uid 10001 --home-dir /app opspilot \
    && mkdir -p /data/trace_store \
    && chown -R opspilot /data

WORKDIR /app
COPY --from=build /wheels /wheels
# Base image stays lean; for Langfuse install "opspilot[observability]" instead.
RUN pip install --no-cache-dir /wheels/*.whl && rm -rf /wheels

# Knowledge corpus for hybrid RAG (runbooks, postmortems, incident history).
COPY --chown=opspilot data ./data

USER opspilot
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"

CMD ["uvicorn", "opspilot.server:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers"]
