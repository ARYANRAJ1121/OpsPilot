"""
Scored pipeline metrics extracted from a completed graph state.

Used by ``eval_harness.run_scenario`` to attach numeric metrics alongside
pass/fail checks.  These are the numbers you diff between critic-ON and
critic-OFF to get your one interview sentence.
"""

from __future__ import annotations

from typing import Any


def score_state(state: dict[str, Any]) -> dict[str, float]:
    """Extract numeric quality metrics from a completed pipeline state."""
    metrics: dict[str, float] = {}

    # -- groundedness: fraction of evidence refs that resolve to real tool outputs
    metrics["groundedness"] = _groundedness(state)

    # -- tool_precision: provenance-approved / total-proposed
    metrics["tool_precision"] = _tool_precision(state)

    # -- retrieval_relevance: from structured RetrievalMetadata
    metrics["retrieval_relevance"] = _retrieval_relevance(state)

    # -- retrieval_iterations: how many query passes the retriever needed
    metrics["retrieval_iterations"] = _retrieval_iterations(state)

    # -- escalation: 1.0 if escalated, 0.0 otherwise
    metrics["escalation"] = 1.0 if state.get("escalation") is not None else 0.0

    # -- gate_pass_rate: fraction of gates passed (provenance + policy)
    metrics["gate_pass_rate"] = _gate_pass_rate(state)

    # -- pipeline_completion: 1.0 if reached a terminal state
    metrics["pipeline_completion"] = _pipeline_completion(state)

    # -- step_count: number of trace entries
    traces = state.get("traces") or []
    metrics["step_count"] = float(len(traces))

    return {k: round(v, 4) for k, v in metrics.items()}


def aggregate_metrics(rows: list[dict[str, float]]) -> dict[str, float]:
    """Mean of each metric across multiple scenario runs."""
    if not rows:
        return {}
    keys = rows[0].keys()
    count = len(rows)
    return {k: round(sum(r.get(k, 0.0) for r in rows) / count, 4) for k in keys}


# ---------------------------------------------------------------------------
# Individual metric extractors
# ---------------------------------------------------------------------------


def _groundedness(state: dict[str, Any]) -> float:
    prov = state.get("provenance")
    if prov is None:
        return 0.0
    total_refs = 0
    resolved_refs = 0
    # Collect all tool output IDs from investigation + knowledge
    known_ids: set[str] = set()
    for key in ("investigation", "knowledge"):
        obj = state.get(key)
        if obj is not None and hasattr(obj, "tool_outputs"):
            for t in obj.tool_outputs:
                known_ids.add(str(t.tool_output_id))

    all_proposals = list(prov.approved_proposals) + list(prov.rejected_proposals)
    for p in all_proposals:
        for ref in p.evidence_refs:
            total_refs += 1
            if str(ref) in known_ids:
                resolved_refs += 1
    return resolved_refs / max(total_refs, 1)


def _tool_precision(state: dict[str, Any]) -> float:
    prov = state.get("provenance")
    if prov is None:
        return 0.0
    approved = len(prov.approved_proposals)
    total = approved + len(prov.rejected_proposals)
    return approved / max(total, 1)


def _retrieval_relevance(state: dict[str, Any]) -> float:
    knowledge = state.get("knowledge")
    if knowledge is None:
        return 0.0
    meta = getattr(knowledge, "retrieval_metadata", None)
    if meta is None:
        return 0.0
    return float(meta.relevance_score)


def _retrieval_iterations(state: dict[str, Any]) -> float:
    knowledge = state.get("knowledge")
    if knowledge is None:
        return 0.0
    meta = getattr(knowledge, "retrieval_metadata", None)
    if meta is None:
        return 1.0
    return float(meta.iterations)


def _gate_pass_rate(state: dict[str, Any]) -> float:
    gates_checked = 0
    gates_passed = 0
    prov = state.get("provenance")
    if prov is not None:
        gates_checked += 1
        if prov.passed:
            gates_passed += 1
    policy = state.get("policy")
    if policy is not None:
        gates_checked += 1
        if policy.all_approved:
            gates_passed += 1
    return gates_passed / max(gates_checked, 1)


def _pipeline_completion(state: dict[str, Any]) -> float:
    if state.get("execution") is not None:
        return 1.0
    if state.get("escalation") is not None:
        return 1.0
    return 0.0
