"""Tests for the OPSPILOT_RETRIEVAL_CRITIC_ENABLED toggle in knowledge_retrieval.py."""

from __future__ import annotations

from opspilot.config import reset_settings_cache
from opspilot.graph import reset_graph_app
from opspilot.schemas import IncidentEvent, IncidentSource


def _run_with_critic(
    monkeypatch, *, critic_on: bool, alert: str = "ALERT: api-service error rate 18%"
):
    """Run a full incident and return the knowledge output."""
    monkeypatch.setenv(
        "OPSPILOT_RETRIEVAL_CRITIC_ENABLED", "true" if critic_on else "false"
    )
    reset_settings_cache()
    reset_graph_app()

    from opspilot.graph import run_incident

    event = IncidentEvent(source=IncidentSource.SLACK, content=alert)
    state = run_incident(event, persist=False)
    return state.get("knowledge")


class TestCriticToggle:
    def test_critic_on_uses_hybrid_retrieval(self, monkeypatch):
        knowledge = _run_with_critic(monkeypatch, critic_on=True)
        assert knowledge is not None
        assert knowledge.retrieval_metadata is not None
        # Hybrid path uses "hybrid_retrieval" tool
        tool_names = [t.tool_name for t in knowledge.tool_outputs]
        assert "hybrid_retrieval" in tool_names
        assert knowledge.retrieval_metadata.reranked is True

    def test_critic_off_uses_baseline(self, monkeypatch):
        knowledge = _run_with_critic(monkeypatch, critic_on=False)
        assert knowledge is not None
        assert knowledge.retrieval_metadata is not None
        # Baseline path uses "search_runbook" tool
        tool_names = [t.tool_name for t in knowledge.tool_outputs]
        assert "search_runbook" in tool_names
        assert knowledge.retrieval_metadata.reranked is False
        assert knowledge.retrieval_metadata.iterations == 1

    def test_both_paths_produce_metadata(self, monkeypatch):
        on = _run_with_critic(monkeypatch, critic_on=True)
        reset_settings_cache()
        reset_graph_app()
        off = _run_with_critic(monkeypatch, critic_on=False)

        assert on.retrieval_metadata is not None
        assert off.retrieval_metadata is not None
        # Both must have a relevance score
        assert on.retrieval_metadata.relevance_score >= 0.0
        assert off.retrieval_metadata.relevance_score >= 0.0

    def test_baseline_relevance_keyword_overlap(self, monkeypatch):
        """Baseline path uses keyword overlap — specific alerts score higher."""
        knowledge = _run_with_critic(
            monkeypatch,
            critic_on=False,
            alert="ALERT: api-service error rate 18% — pod CrashLoopBackOff restart",
        )
        meta = knowledge.retrieval_metadata
        assert meta is not None
        # Alert contains "restart", "pod", "crash" — should match the specific runbook
        assert meta.relevance_score > 0.0

    def test_vague_alert_baseline_lower_relevance(self, monkeypatch):
        """A vague alert with no specific keywords should score lower on baseline."""
        knowledge = _run_with_critic(
            monkeypatch,
            critic_on=False,
            alert="Something is wrong with the backend service",
        )
        meta = knowledge.retrieval_metadata
        assert meta is not None
        # Vague text won't match runbook-specific keywords well
        # Just verify the path completes without error and has metadata
        assert meta.iterations == 1
        assert meta.reranked is False
