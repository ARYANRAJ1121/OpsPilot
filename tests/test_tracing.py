"""Langfuse tracer no-ops safely when unset."""

from __future__ import annotations

from opspilot.config import reset_settings_cache
from opspilot.tracing import flush_langfuse, reset_langfuse_client, trace_span


def test_trace_span_noop_without_keys(monkeypatch) -> None:
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    reset_settings_cache()
    reset_langfuse_client()
    with trace_span("test.span", metadata={"k": "v"}) as span:
        assert span is None
    flush_langfuse()
