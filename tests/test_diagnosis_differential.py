"""Differential diagnosis: the leading cause and confidence follow the evidence."""

from __future__ import annotations

from uuid import uuid4

from opspilot.agents.evidence_diagnosis import run_evidence_diagnosis
from opspilot.schemas import InvestigationOutput, KnowledgeRetrievalOutput, ToolOutput


def _tool(name: str, result: dict) -> ToolOutput:
    return ToolOutput(tool_name=name, parameters={}, result=result, success=True)


def _diagnose(*tools: ToolOutput):
    event_id = uuid4()
    return run_evidence_diagnosis(
        InvestigationOutput(event_id=event_id, tool_outputs=list(tools), findings_summary="f"),
        KnowledgeRetrievalOutput(event_id=event_id, tool_outputs=[], articles_summary="k"),
    )


HEALTHY_PODS = _tool("list_pods", {"pods": [{"name": "a", "status": "Running", "restarts": 0}]})
QUIET_LOGS = _tool("fetch_logs", {"lines": ["[INFO] ok"], "total_errors_last_5m": 0})


def test_crashloop_leads_when_pods_crash() -> None:
    d = _diagnose(
        _tool("list_pods", {"pods": [{"status": "CrashLoopBackOff", "restarts": 9}]}),
        _tool("read_metrics", {"error_rate_pct": 25, "cpu_pct": 40, "memory_pct": 50}),
        QUIET_LOGS,
    )
    assert "crash-looping" in d.hypotheses[0].statement
    assert d.hypotheses[0].supporting_evidence
    assert d.confidence_score >= 0.7


def test_upstream_leads_without_crashloop() -> None:
    d = _diagnose(
        HEALTHY_PODS,
        _tool("read_metrics", {"error_rate_pct": 15, "p99_latency_ms": 5000,
                               "cpu_pct": 30, "memory_pct": 40}),
        _tool("fetch_logs", {"lines": ["upstream responded with 503", "timeout after 30s"]}),
        _tool("query_apm", {"top_errors": [{"error": "TimeoutError"}]}),
    )
    assert "upstream" in d.hypotheses[0].statement
    crash = next(h for h in d.hypotheses if "crash-looping" in h.statement)
    assert crash.contradicting_evidence  # healthy pods rule it out
    assert "crash-looping" not in d.diagnosis.split("Primary cause hypothesis:")[1].split(".")[0]


def test_deploy_regression_detected() -> None:
    d = _diagnose(
        HEALTHY_PODS,
        QUIET_LOGS,
        _tool("get_deployment_status", {"rollout_status": "degraded",
                                        "current_image": "api:v2", "previous_image": "api:v1"}),
    )
    assert "deployment" in d.hypotheses[0].statement


def test_ambiguous_evidence_stays_below_auto_execute() -> None:
    # Crashloop and saturation equally supported -> a human should decide.
    d = _diagnose(
        _tool("list_pods", {"pods": [{"status": "CrashLoopBackOff", "restarts": 1}]}),
        _tool("read_metrics", {"error_rate_pct": 5, "cpu_pct": 95, "memory_pct": 95}),
        QUIET_LOGS,
    )
    assert d.confidence_score < 0.7


def test_no_signal_low_confidence() -> None:
    d = _diagnose(HEALTHY_PODS, QUIET_LOGS)
    assert d.confidence_score <= 0.2
