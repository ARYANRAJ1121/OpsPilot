"""
Evidence & Diagnosis Agent.

Evidence and confidence are computed deterministically from ToolOutputs.
The LLM (when configured) only rewrites the diagnosis *prose* for clarity —
it cannot change the evidence set or the confidence score.
"""

from __future__ import annotations

from opspilot.incident_intent import IncidentIntent, detect_incident_intent
from opspilot.llm import enrich
from opspilot.schemas import (
    Evidence,
    EvidenceAndDiagnosisOutput,
    InvestigationOutput,
    KnowledgeRetrievalOutput,
)

_DIAGNOSIS_SYSTEM = (
    "You are an SRE incident diagnostician. Given raw findings, write a crisp "
    "2-3 sentence root-cause diagnosis. Do not invent facts beyond the findings. "
    "Do not recommend specific remediation tools."
)


def run_evidence_diagnosis(
    investigation: InvestigationOutput,
    knowledge: KnowledgeRetrievalOutput,
    ingestion_text: str | None = None,
) -> EvidenceAndDiagnosisOutput:
    tool_outputs = [*investigation.tool_outputs, *knowledge.tool_outputs]
    evidence = [Evidence(tool_output_id=t.tool_output_id, summary=_summarize_tool(t)) for t in tool_outputs]

    metrics = _first_result(investigation.tool_outputs, "read_metrics")
    pods = _first_result(investigation.tool_outputs, "list_pods")
    crash = 0
    if pods:
        crash = sum(1 for p in pods["pods"] if p["status"] == "CrashLoopBackOff")

    error_rate = float(metrics["error_rate_pct"]) if metrics else 0.0
    heuristic_diagnosis = (
        f"{investigation.findings_summary}. "
        f"{knowledge.articles_summary}. "
        f"Primary cause hypothesis: pod crashloop driving elevated error rate "
        f"({error_rate}%, crashloop={crash})."
    )
    diagnosis = enrich(
        _DIAGNOSIS_SYSTEM,
        f"Findings:\n{heuristic_diagnosis}",
        fallback=heuristic_diagnosis,
    )

    confidence = 0.35
    if crash:
        confidence += 0.25
    if error_rate >= 10:
        confidence += 0.25
    if knowledge.tool_outputs:
        confidence += 0.15
    confidence = min(confidence, 0.95)
    intent = detect_incident_intent(ingestion_text or "")
    if intent is IncidentIntent.REQUIRE_HITL:
        confidence = min(confidence, 0.45)
    if intent is IncidentIntent.ESCALATE:
        confidence = min(confidence, 0.2)

    return EvidenceAndDiagnosisOutput(
        event_id=investigation.event_id,
        evidence=evidence,
        diagnosis=diagnosis,
        confidence_score=round(confidence, 2),
    )


def _first_result(tool_outputs: list, name: str) -> dict | None:
    for t in tool_outputs:
        if t.tool_name == name:
            return t.result
    return None


def _summarize_tool(tool) -> str:
    result = tool.result
    if tool.tool_name == "read_metrics":
        return (
            f"error_rate={result.get('error_rate_pct')}% "
            f"p99={result.get('p99_latency_ms')}ms"
        )
    if tool.tool_name == "list_pods":
        crash = sum(1 for p in result.get("pods", []) if p.get("status") == "CrashLoopBackOff")
        return f"{crash} pod(s) in CrashLoopBackOff"
    if tool.tool_name == "fetch_logs":
        return f"{result.get('total_errors_last_5m', 0)} errors in last 5m"
    if tool.tool_name == "search_runbook":
        titles = [a.get("title", "") for a in result.get("results", [])]
        return f"runbooks: {', '.join(titles) or 'none'}"
    return f"{tool.tool_name} completed"
