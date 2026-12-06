"""
Focused evaluation suite for OpsPilot decision-gating logic.

These cases exercise provenance, policy tiers, and confidence routing in
isolation (no full Slack path, no LLM required). Complementary to the
end-to-end scenarios in ``eval_harness.py``.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from opspilot.confidence_router import run_confidence_router
from opspilot.config import get_settings, reset_settings_cache
from opspilot.policy_engine import run_policy_engine
from opspilot.provenance_gate import check_provenance
from opspilot.schemas import (
    ActionPlannerOutput,
    ActionProposal,
    PolicyEngineResult,
    ProvenanceCheckResult,
    RoutingDecision,
    ToolOutput,
    ToolPermissionTier,
)


@dataclass(frozen=True)
class GateCase:
    name: str
    run: Callable[[], tuple[bool, str]]


def _tool(name: str = "fetch_logs") -> ToolOutput:
    return ToolOutput(
        tool_name=name,
        parameters={"service": "api"},
        result={"ok": True},
    )


def _proposal(
    tool_name: str,
    evidence: list[ToolOutput],
    *,
    empty_refs: bool = False,
) -> ActionProposal:
    refs = [] if empty_refs else [t.tool_output_id for t in evidence]
    return ActionProposal(
        tool_name=tool_name,
        parameters={"service": "api"},
        evidence_refs=refs,
        rationale="gate-eval",
    )


def _case_provenance_accepts_valid_refs() -> tuple[bool, str]:
    tools = [_tool("fetch_logs"), _tool("read_metrics")]
    planner = ActionPlannerOutput(
        event_id=uuid4(),
        proposals=[_proposal("restart_service", tools)],
    )
    result = check_provenance(planner, tools)
    if not result.passed or len(result.approved_proposals) != 1:
        return False, f"expected pass with 1 proposal, got {result}"
    return True, "valid evidence_refs approved"


def _case_provenance_rejects_empty_refs() -> tuple[bool, str]:
    tools = [_tool()]
    planner = ActionPlannerOutput(
        event_id=uuid4(),
        proposals=[_proposal("restart_service", tools, empty_refs=True)],
    )
    result = check_provenance(planner, tools)
    if result.passed or result.approved_proposals:
        return False, "empty evidence_refs should fail provenance"
    return True, "empty evidence_refs rejected"


def _case_provenance_rejects_unknown_refs() -> tuple[bool, str]:
    real = [_tool()]
    foreign = _tool("read_metrics")
    planner = ActionPlannerOutput(
        event_id=uuid4(),
        proposals=[
            ActionProposal(
                tool_name="restart_service",
                parameters={"service": "api"},
                evidence_refs=[foreign.tool_output_id],
                rationale="hallucinated ref",
            )
        ],
    )
    result = check_provenance(planner, real)
    if result.passed:
        return False, "foreign tool_output_id should fail provenance"
    return True, "unknown evidence_refs rejected"


def _prov_pass(proposals: list[ActionProposal]) -> ProvenanceCheckResult:
    return ProvenanceCheckResult(
        passed=bool(proposals),
        approved_proposals=proposals,
        rejected_proposals=[],
        rejection_reasons={},
    )


def _case_policy_tier2_no_human() -> tuple[bool, str]:
    tools = [_tool(), _tool("list_pods")]
    prop = _proposal("restart_service", tools)
    prov = _prov_pass([prop])
    policy = run_policy_engine(prov, uuid4())
    if policy.any_requires_human:
        return False, "restart_service is Tier 2 — should not require human"
    if not policy.all_approved:
        return False, "Tier 2 should be auto-approved by policy"
    return True, "Tier 2 reversible write auto-approved"


def _case_policy_tier3_requires_human() -> tuple[bool, str]:
    tools = [_tool()]
    prop = ActionProposal(
        tool_name="delete_resource",
        parameters={"resource": "pvc/data"},
        evidence_refs=[tools[0].tool_output_id],
        rationale="destructive",
    )
    prov = _prov_pass([prop])
    policy = run_policy_engine(prov, uuid4())
    if not policy.any_requires_human:
        return False, "delete_resource is Tier 3 — must require human"
    return True, "Tier 3 high-risk requires human"


def _case_policy_unknown_tool_fail_safe() -> tuple[bool, str]:
    tools = [_tool()]
    prop = ActionProposal(
        tool_name="drop_production_database",
        parameters={},
        evidence_refs=[tools[0].tool_output_id],
        rationale="unknown",
    )
    prov = _prov_pass([prop])
    policy = run_policy_engine(prov, uuid4())
    if not policy.any_requires_human:
        return False, "unknown tools must default to high-risk / human required"
    tier = policy.decisions[0].permission_tier if policy.decisions else None
    if tier is not ToolPermissionTier.HIGH_RISK_WRITE:
        return False, f"expected HIGH_RISK_WRITE, got {tier}"
    return True, "unknown tool treated as high-risk"


def _run_confidence(
    *,
    score: float,
    passed: bool,
    requires_human: bool,
    threshold: str | None = None,
) -> RoutingDecision:
    saved = os.environ.get("OPSPILOT_CONFIDENCE_THRESHOLD")
    try:
        if threshold is not None:
            os.environ["OPSPILOT_CONFIDENCE_THRESHOLD"] = threshold
            reset_settings_cache()
            _ = get_settings()

        tools = [_tool()]
        prop = _proposal("restart_service", tools)
        prov = ProvenanceCheckResult(
            passed=passed,
            approved_proposals=[prop] if passed else [],
            rejected_proposals=[] if passed else [prop],
            rejection_reasons={} if passed else {str(prop.proposal_id): "no evidence"},
        )
        # Build a minimal policy result via the engine when passed
        if passed:
            policy = run_policy_engine(prov, uuid4())
            if requires_human:
                # Force human path by using a Tier-3 proposal instead
                risky = ActionProposal(
                    tool_name="delete_resource",
                    parameters={"resource": "x"},
                    evidence_refs=[tools[0].tool_output_id],
                    rationale="force human",
                )
                policy = run_policy_engine(_prov_pass([risky]), uuid4())
                prov = _prov_pass([risky])
        else:
            policy = PolicyEngineResult(
                event_id=uuid4(),
                decisions=[],
                all_approved=False,
                any_requires_human=False,
            )

        out = run_confidence_router(uuid4(), score, prov, policy)
        return out.routing_decision
    finally:
        if threshold is not None:
            if saved is None:
                os.environ.pop("OPSPILOT_CONFIDENCE_THRESHOLD", None)
            else:
                os.environ["OPSPILOT_CONFIDENCE_THRESHOLD"] = saved
            reset_settings_cache()


def _case_confidence_auto_execute() -> tuple[bool, str]:
    decision = _run_confidence(score=0.95, passed=True, requires_human=False, threshold="0.7")
    if decision is not RoutingDecision.AUTO_EXECUTE:
        return False, f"expected AUTO_EXECUTE, got {decision}"
    return True, "high confidence + safe policy -> auto_execute"


def _case_confidence_low_score_hitl() -> tuple[bool, str]:
    decision = _run_confidence(score=0.4, passed=True, requires_human=False, threshold="0.7")
    if decision is not RoutingDecision.REQUIRE_HUMAN_APPROVAL:
        return False, f"expected REQUIRE_HUMAN_APPROVAL, got {decision}"
    return True, "low confidence -> human approval"


def _case_confidence_provenance_fail_escalates() -> tuple[bool, str]:
    decision = _run_confidence(score=0.99, passed=False, requires_human=False, threshold="0.7")
    if decision is not RoutingDecision.ESCALATE:
        return False, f"expected ESCALATE, got {decision}"
    return True, "provenance fail -> escalate"


def _case_confidence_policy_hitl() -> tuple[bool, str]:
    decision = _run_confidence(score=0.99, passed=True, requires_human=True, threshold="0.7")
    if decision is not RoutingDecision.REQUIRE_HUMAN_APPROVAL:
        return False, f"expected REQUIRE_HUMAN_APPROVAL, got {decision}"
    return True, "Tier 3 policy -> human approval"


GATE_CASES: list[GateCase] = [
    GateCase("provenance_accepts_valid_refs", _case_provenance_accepts_valid_refs),
    GateCase("provenance_rejects_empty_refs", _case_provenance_rejects_empty_refs),
    GateCase("provenance_rejects_unknown_refs", _case_provenance_rejects_unknown_refs),
    GateCase("policy_tier2_no_human", _case_policy_tier2_no_human),
    GateCase("policy_tier3_requires_human", _case_policy_tier3_requires_human),
    GateCase("policy_unknown_tool_fail_safe", _case_policy_unknown_tool_fail_safe),
    GateCase("confidence_auto_execute", _case_confidence_auto_execute),
    GateCase("confidence_low_score_hitl", _case_confidence_low_score_hitl),
    GateCase("confidence_provenance_fail_escalates", _case_confidence_provenance_fail_escalates),
    GateCase("confidence_policy_hitl", _case_confidence_policy_hitl),
]


def run_gate_eval_suite(cases: list[GateCase] | None = None) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for case in cases or GATE_CASES:
        try:
            ok, detail = case.run()
        except Exception as exc:  # pragma: no cover - surface unexpected errors
            ok, detail = False, f"exception: {exc}"
        rows.append({"name": case.name, "ok": ok, "detail": detail})
    passed = sum(1 for r in rows if r["ok"])
    return {
        "total": len(rows),
        "passed": passed,
        "failed": len(rows) - passed,
        "results": rows,
    }
