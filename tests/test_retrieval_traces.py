from __future__ import annotations

from opspilot.graph import run_incident
from opspilot.schemas import IncidentEvent, IncidentSource


def test_knowledge_trace_contains_version_and_document_ids() -> None:
    state = run_incident(
        IncidentEvent(
            source=IncidentSource.SLACK,
            content="ALERT: api-service CrashLoopBackOff after deployment",
        ),
        persist=False,
    )
    knowledge = next(
        trace for trace in state["traces"] if trace.agent_name == "knowledge_retrieval"
    )
    assert knowledge.extra["prompt_version"]
    assert knowledge.extra["retrieved_document_ids"]
    assert knowledge.extra["tool_calls"] == ["hybrid_retrieval"]
