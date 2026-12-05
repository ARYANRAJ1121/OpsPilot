"""Pytest defaults — hermetic env, ephemeral memory checkpointer + temp approval queue."""

from __future__ import annotations

import os

import pytest

# Variables a developer's local .env may set. Tests must never pick these up:
# a real GROQ_API_KEY makes every pipeline test call the live LLM (slow and
# non-deterministic), and tokens/thresholds change gate behaviour.
_HERMETIC_PREFIXES = ("OPSPILOT_", "SLACK_", "LANGFUSE_", "GROQ_")


@pytest.fixture(autouse=True)
def _ephemeral_persistence(monkeypatch: pytest.MonkeyPatch, tmp_path):
    for name in list(os.environ):
        if name.startswith(_HERMETIC_PREFIXES):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPSPILOT_LLM_ENABLED", "false")
    monkeypatch.setenv("OPSPILOT_TRACE_DIR", str(tmp_path / "traces"))
    monkeypatch.setenv("OPSPILOT_CHECKPOINT_BACKEND", "memory")
    monkeypatch.setenv(
        "OPSPILOT_APPROVAL_QUEUE_PATH", str(tmp_path / "pending_approvals.json")
    )
    monkeypatch.setenv("OPSPILOT_REMEDIATION_MODE", "simulated")
    monkeypatch.setenv("OPSPILOT_WEBHOOK_REQUIRE_SIGNATURES", "false")

    from opspilot.approval_queue import clear_queue
    from opspilot.config import reset_settings_cache
    from opspilot.graph import reset_graph_app
    from opspilot.rag import reset_retriever_cache

    reset_settings_cache()
    reset_graph_app()
    reset_retriever_cache()
    clear_queue()
    yield
    clear_queue()
    reset_graph_app()
    reset_retriever_cache()
    reset_settings_cache()
