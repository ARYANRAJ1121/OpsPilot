"""
Optional Langfuse tracing for OpsPilot.

Enabled when LANGFUSE_PUBLIC_KEY + LANGFUSE_SECRET_KEY are set (and
OPSPILOT_LANGFUSE_ENABLED is not false). Missing SDK or keys → no-op.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import structlog

log = structlog.get_logger(__name__)

_client: Any | None = None
_init_attempted = False


def _get_client() -> Any | None:
    global _client, _init_attempted
    if _init_attempted:
        return _client
    _init_attempted = True

    try:
        from opspilot.config import get_settings

        settings = get_settings()
    except Exception:  # pragma: no cover
        return None

    if not settings.langfuse_enabled:
        return None
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        return None

    try:
        from langfuse import Langfuse
    except ImportError:
        log.warning("langfuse.sdk_missing", hint="pip install 'opspilot[observability]'")
        return None

    _client = Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key,
        host=settings.langfuse_host,
    )
    log.info("langfuse.client_ready", host=settings.langfuse_host)
    return _client


def reset_langfuse_client() -> None:
    """Clear cached client (tests / settings reload)."""
    global _client, _init_attempted
    _client = None
    _init_attempted = False


@contextmanager
def trace_span(
    name: str,
    *,
    metadata: dict[str, Any] | None = None,
    input: Any | None = None,
    output: Any | None = None,
) -> Iterator[Any | None]:
    """
    Open a Langfuse span when configured; otherwise yield None.

    Callers may set ``span`` attributes if the object supports them; we keep
    usage defensive so missing/old SDKs never break the pipeline.
    """
    client = _get_client()
    if client is None:
        yield None
        return

    span = None
    try:
        # Langfuse v2/v3 style — start_as_current_span preferred when present
        if hasattr(client, "start_as_current_span"):
            with client.start_as_current_span(name=name) as span:
                if metadata and hasattr(span, "update"):
                    span.update(metadata=metadata)
                if input is not None and hasattr(span, "update"):
                    span.update(input=input)
                yield span
                if output is not None and hasattr(span, "update"):
                    span.update(output=output)
            return

        if hasattr(client, "trace"):
            trace = client.trace(name=name, metadata=metadata or {}, input=input)
            span = trace.span(name=name, metadata=metadata or {}, input=input)
            yield span
            if span is not None and hasattr(span, "end"):
                span.end(output=output)
            return

        yield None
    except Exception as exc:  # pragma: no cover - never break incident path
        log.debug("langfuse.span_failed", name=name, error=str(exc))
        yield None


def flush_langfuse() -> None:
    client = _get_client()
    if client is not None and hasattr(client, "flush"):
        try:
            client.flush()
        except Exception:  # pragma: no cover
            pass
