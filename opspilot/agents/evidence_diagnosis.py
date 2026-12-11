"""
Evidence & Diagnosis Agent.

Evidence and confidence are computed deterministically from ToolOutputs.
The LLM (when configured) only rewrites the diagnosis *prose* for clarity —
it cannot change the evidence set, the ranking, or the confidence score.

Diagnosis is differential, not scripted: every candidate cause in
``_CANDIDATES`` is scored against the signals that the tools actually
returned. Each signal carries a weight and cites the Evidence item it came
from; observations that rule a cause out are recorded as contradicting
evidence. Confidence then reflects both how well the leading cause is
supported and how clearly it beats the runner-up, so an ambiguous incident
(two causes equally plausible) routes to a human instead of auto-executing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from opspilot.incident_intent import IncidentIntent, detect_incident_intent
from opspilot.llm import enrich
from opspilot.schemas import (
    Evidence,
    EvidenceAndDiagnosisOutput,
    Hypothesis,
    InvestigationOutput,
    KnowledgeRetrievalOutput,
    ToolOutput,
)

_DIAGNOSIS_SYSTEM = (
    "You are an SRE incident diagnostician. Given raw findings, write a crisp "
    "2-3 sentence root-cause diagnosis. Do not invent facts beyond the findings. "
    "Do not recommend specific remediation tools."
)

# Thresholds for treating a metric as abnormal.
_ERROR_RATE_HIGH_PCT = 10.0
_P99_HIGH_MS = 2000
_CPU_HIGH_PCT = 85.0
_MEMORY_HIGH_PCT = 90.0

_UPSTREAM_MARKERS = ("timeout", "timed out", "503", "502", "504", "connection reset",
                     "connectionreset", "upstream", "refused")
_OOM_MARKERS = ("oom", "out of memory", "oomkilled")


@dataclass
class _Candidate:
    """A possible root cause and the evidence for and against it."""

    key: str
    statement: str
    score: float = 0.0
    support: list[str] = field(default_factory=list)
    contradict: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def add(self, weight: float, evidence_id: str | None, note: str) -> None:
        self.score += weight
        self.notes.append(note)
        if evidence_id and evidence_id not in self.support:
            self.support.append(evidence_id)

    def against(self, evidence_id: str | None, penalty: float = 0.15) -> None:
        self.score -= penalty
        if evidence_id and evidence_id not in self.contradict:
            self.contradict.append(evidence_id)

    @property
    def confidence(self) -> float:
        return round(max(0.0, min(self.score, 0.95)), 2)


def _new_candidates() -> dict[str, _Candidate]:
    return {
        "crashloop": _Candidate(
            "crashloop", "Application pods are crash-looping, reducing serving capacity."
        ),
        "deploy": _Candidate(
            "deploy", "A recent deployment introduced a regression."
        ),
        "upstream": _Candidate(
            "upstream", "An upstream dependency is timing out or failing."
        ),
        "saturation": _Candidate(
            "saturation", "Resource saturation (CPU/memory) is degrading the service."
        ),
    }


def run_evidence_diagnosis(
    investigation: InvestigationOutput,
    knowledge: KnowledgeRetrievalOutput,
    ingestion_text: str | None = None,
) -> EvidenceAndDiagnosisOutput:
    tool_outputs = [*investigation.tool_outputs, *knowledge.tool_outputs]
    evidence = [_to_evidence(t, index) for index, t in enumerate(tool_outputs, 1)]
    by_tool: dict[str, tuple[dict[str, Any], str | None]] = {}
    for tool, ev in zip(tool_outputs, evidence):
        by_tool.setdefault(tool.tool_name, (tool.result or {}, ev.evidence_id))

    candidates = _score(by_tool)
    ranked = sorted(candidates.values(), key=lambda c: c.score, reverse=True)
    top, runner_up = ranked[0], ranked[1]

    error_rate = _num(by_tool.get("read_metrics", ({}, None))[0].get("error_rate_pct"))
    if top.score <= 0:
        cause = "no single cause is supported by the collected evidence"
    else:
        cause = f"{top.statement} ({'; '.join(top.notes)})"
    alternatives = [c for c in ranked[1:] if c.score > 0]
    alt_text = (
        " Alternatives considered: "
        + "; ".join(f"{c.key} ({c.confidence:.2f})" for c in alternatives)
        + "."
        if alternatives
        else ""
    )
    heuristic_diagnosis = (
        f"{investigation.findings_summary}. "
        f"{knowledge.articles_summary}. "
        f"Primary cause hypothesis: {cause}. "
        f"Observed error rate {error_rate}%.{alt_text}"
    )
    diagnosis = enrich(
        _DIAGNOSIS_SYSTEM,
        f"Findings:\n{heuristic_diagnosis}",
        fallback=heuristic_diagnosis,
    )

    confidence = _overall_confidence(
        top, runner_up, has_symptom=error_rate >= _ERROR_RATE_HIGH_PCT,
        has_knowledge=bool(knowledge.tool_outputs),
    )
    intent = detect_incident_intent(ingestion_text or "")
    if intent is IncidentIntent.REQUIRE_HITL:
        confidence = min(confidence, 0.45)
    if intent is IncidentIntent.ESCALATE:
        confidence = min(confidence, 0.2)

    hypotheses = [
        Hypothesis(
            hypothesis_id=f"H{rank}",
            statement=c.statement,
            supporting_evidence=c.support,
            contradicting_evidence=c.contradict,
            confidence=c.confidence,
        )
        for rank, c in enumerate(ranked, 1)
    ]
    return EvidenceAndDiagnosisOutput(
        event_id=investigation.event_id,
        evidence=evidence,
        diagnosis=diagnosis,
        confidence_score=round(confidence, 2),
        hypotheses=hypotheses,
    )


def _score(by_tool: dict[str, tuple[dict[str, Any], str | None]]) -> dict[str, _Candidate]:
    """Score each candidate cause against whatever signals the tools returned."""
    c = _new_candidates()

    pods, pods_ev = by_tool.get("list_pods", ({}, None))
    if "list_pods" in by_tool:
        pod_list = pods.get("pods", []) or []
        crash = [p for p in pod_list if p.get("status") == "CrashLoopBackOff"]
        oom = [p for p in pod_list if _has_marker(str(p.get("reason", "")), _OOM_MARKERS)]
        if crash:
            c["crashloop"].add(0.5, pods_ev, f"{len(crash)} pod(s) in CrashLoopBackOff")
            if max(int(p.get("restarts", 0) or 0) for p in crash) >= 5:
                c["crashloop"].add(0.1, pods_ev, "high restart count")
        else:
            c["crashloop"].against(pods_ev, penalty=0.3)
        if oom:
            c["saturation"].add(0.3, pods_ev, f"{len(oom)} pod(s) OOMKilled")

    metrics, metrics_ev = by_tool.get("read_metrics", ({}, None))
    if "read_metrics" in by_tool:
        error_rate = _num(metrics.get("error_rate_pct"))
        p99 = _num(metrics.get("p99_latency_ms"))
        cpu = _num(metrics.get("cpu_pct"))
        mem = _num(metrics.get("memory_pct"))
        if error_rate >= _ERROR_RATE_HIGH_PCT and c["crashloop"].support:
            c["crashloop"].add(0.2, metrics_ev, f"error_rate={error_rate}%")
        if p99 >= _P99_HIGH_MS:
            c["upstream"].add(0.15, metrics_ev, f"p99={p99:.0f}ms")
        if cpu >= _CPU_HIGH_PCT:
            c["saturation"].add(0.3, metrics_ev, f"cpu={cpu}%")
        if mem >= _MEMORY_HIGH_PCT:
            c["saturation"].add(0.3, metrics_ev, f"memory={mem}%")
        if cpu and cpu < 60 and mem and mem < 70:
            c["saturation"].against(metrics_ev)

    logs, logs_ev = by_tool.get("fetch_logs", ({}, None))
    if "fetch_logs" in by_tool:
        lines = " ".join(str(line) for line in logs.get("lines", []) or []).lower()
        if _has_marker(lines, _UPSTREAM_MARKERS):
            c["upstream"].add(0.3, logs_ev, "timeouts/5xx from upstream in logs")
        else:
            c["upstream"].against(logs_ev)
        if _has_marker(lines, _OOM_MARKERS):
            c["saturation"].add(0.2, logs_ev, "OOM in logs")

    apm, apm_ev = by_tool.get("query_apm", ({}, None))
    if "query_apm" in by_tool:
        errors = " ".join(str(e.get("error", "")) for e in apm.get("top_errors", []) or [])
        if _has_marker(errors.lower(), _UPSTREAM_MARKERS):
            c["upstream"].add(0.15, apm_ev, "connection/timeout errors in APM traces")

    deploy, deploy_ev = by_tool.get("get_deployment_status", ({}, None))
    if "get_deployment_status" in by_tool:
        changed = deploy.get("current_image") and deploy.get("current_image") != deploy.get(
            "previous_image"
        )
        if str(deploy.get("rollout_status", "")).lower() in {"degraded", "failed"}:
            c["deploy"].add(0.4, deploy_ev, "rollout degraded")
        if changed:
            c["deploy"].add(0.15, deploy_ev, "image changed in latest rollout")
        if str(deploy.get("rollout_status", "")).lower() in {"complete", "healthy"}:
            c["deploy"].against(deploy_ev)

    for name in ("hybrid_retrieval", "search_runbook"):
        kb, kb_ev = by_tool.get(name, ({}, None))
        text = " ".join(
            f"{r.get('title', '')} {r.get('content', '')}" for r in kb.get("results", []) or []
        ).lower()
        if "deploy" in text or "rollback" in text:
            c["deploy"].add(0.1, kb_ev, "past incidents link this pattern to deploys")

    return c


def _overall_confidence(
    top: _Candidate, runner_up: _Candidate, *, has_symptom: bool, has_knowledge: bool
) -> float:
    """
    Combine support for the leading cause with how clearly it wins.

    A well-supported cause that clearly beats the alternatives scores high; two
    causes with similar support (low margin) keep confidence below the
    auto-execute threshold so a human decides.
    """
    if top.score <= 0:
        return 0.2
    margin = max(0.0, top.score - max(runner_up.score, 0.0))
    confidence = 0.15 + 0.55 * min(top.score, 1.0) + 0.3 * min(margin / 0.4, 1.0)
    if has_symptom:
        confidence += 0.05
    if has_knowledge:
        confidence += 0.05
    return min(confidence, 0.95)


def _has_marker(text: str, markers: tuple[str, ...]) -> bool:
    return any(m in text for m in markers)


def _num(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _summarize_tool(tool: ToolOutput) -> str:
    result = tool.result
    if tool.tool_name == "read_metrics":
        return f"error_rate={result.get('error_rate_pct')}% p99={result.get('p99_latency_ms')}ms"
    if tool.tool_name == "list_pods":
        crash = sum(1 for p in result.get("pods", []) if p.get("status") == "CrashLoopBackOff")
        return f"{crash} pod(s) in CrashLoopBackOff"
    if tool.tool_name == "fetch_logs":
        return f"{result.get('total_errors_last_5m', 0)} errors in last 5m"
    if tool.tool_name in {"search_runbook", "hybrid_retrieval"}:
        titles = [a.get("title", "") for a in result.get("results", [])]
        return f"retrieved evidence: {', '.join(titles) or 'none'}"
    return f"{tool.tool_name} completed"


def _to_evidence(tool: ToolOutput, index: int) -> Evidence:
    result = tool.result
    source = "knowledge_base" if tool.tool_name == "hybrid_retrieval" else "tool"
    content = ""
    if source == "knowledge_base":
        content = " ".join(item.get("content", "") for item in result.get("results", [])[:2])
    return Evidence(
        tool_output_id=tool.tool_output_id,
        evidence_id=f"E{index}",
        source=source,
        source_id=str(tool.tool_output_id),
        summary=_summarize_tool(tool),
        content=content or None,
        service=str(result.get("service") or "") or None,
        evidence_type="retrieval" if source == "knowledge_base" else "observation",
        confidence=1.0,
        provenance={"tool_name": tool.tool_name, "parameters": tool.parameters},
    )
