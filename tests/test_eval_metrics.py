"""Tests for eval_metrics.score_state and aggregate_metrics."""

from __future__ import annotations

from uuid import uuid4

from opspilot.eval_metrics import aggregate_metrics, score_state
from opspilot.schemas import (
    ActionProposal,
    EscalationRecord,
    ExecutionResult,
    PolicyDecision,
    PolicyEngineResult,
    ProvenanceCheckResult,
    ToolOutput,
    ToolPermissionTier,
)


def _tool(name: str = "fetch_logs") -> ToolOutput:
    return ToolOutput(tool_name=name, parameters={"service": "api"}, result={"ok": True})


def _proposal(tool_name: str, evidence: list[ToolOutput]) -> ActionProposal:
    return ActionProposal(
        tool_name=tool_name,
        parameters={"service": "api"},
        evidence_refs=[t.tool_output_id for t in evidence],
        rationale="test",
    )


class TestScoreState:
    def test_empty_state_returns_zeros(self):
        metrics = score_state({})
        assert metrics["groundedness"] == 0.0
        assert metrics["tool_precision"] == 0.0
        assert metrics["retrieval_relevance"] == 0.0
        assert metrics["escalation"] == 0.0
        assert metrics["pipeline_completion"] == 0.0

    def test_successful_execution_scores(self):
        tools = [_tool("fetch_logs"), _tool("read_metrics")]
        prop = _proposal("restart_service", tools)

        from opspilot.schemas import (
            InvestigationOutput,
            KnowledgeRetrievalOutput,
            RetrievalMetadata,
        )

        state = {
            "investigation": InvestigationOutput(
                event_id=uuid4(), tool_outputs=tools, findings_summary="test"
            ),
            "knowledge": KnowledgeRetrievalOutput(
                event_id=uuid4(),
                tool_outputs=[],
                articles_summary="test",
                retrieval_metadata=RetrievalMetadata(relevance_score=0.85),
            ),
            "provenance": ProvenanceCheckResult(
                passed=True,
                approved_proposals=[prop],
                rejected_proposals=[],
                rejection_reasons={},
            ),
            "policy": PolicyEngineResult(
                event_id=uuid4(),
                decisions=[
                    PolicyDecision(
                        proposal_id=prop.proposal_id,
                        tool_name="restart_service",
                        permission_tier=ToolPermissionTier.REVERSIBLE_WRITE,
                        approved=True,
                        requires_human_approval=False,
                    )
                ],
                all_approved=True,
                any_requires_human=False,
            ),
            "execution": ExecutionResult(
                event_id=uuid4(),
                executed_tool_outputs=[_tool("restart_service")],
                success=True,
                summary="ok",
            ),
        }

        metrics = score_state(state)
        assert metrics["groundedness"] == 1.0
        assert metrics["tool_precision"] == 1.0
        assert metrics["retrieval_relevance"] == 0.85
        assert metrics["escalation"] == 0.0
        assert metrics["pipeline_completion"] == 1.0
        assert metrics["gate_pass_rate"] == 1.0

    def test_escalation_scores(self):
        state = {
            "escalation": EscalationRecord(
                event_id=uuid4(), reason="test", severity="HIGH"
            ),
        }
        metrics = score_state(state)
        assert metrics["escalation"] == 1.0
        assert metrics["pipeline_completion"] == 1.0

    def test_partial_provenance_scores(self):
        tools = [_tool()]
        good = _proposal("restart_service", tools)
        bad = ActionProposal(
            tool_name="delete_resource",
            parameters={},
            evidence_refs=[uuid4()],  # foreign ref
            rationale="bad",
        )

        from opspilot.schemas import InvestigationOutput

        state = {
            "investigation": InvestigationOutput(
                event_id=uuid4(), tool_outputs=tools, findings_summary="t"
            ),
            "provenance": ProvenanceCheckResult(
                passed=True,
                approved_proposals=[good],
                rejected_proposals=[bad],
                rejection_reasons={str(bad.proposal_id): "unknown ref"},
            ),
        }

        metrics = score_state(state)
        # good has 1 resolved ref, bad has 1 unresolved → 1/2 = 0.5
        assert metrics["groundedness"] == 0.5
        # 1 approved / 2 total = 0.5
        assert metrics["tool_precision"] == 0.5


class TestAggregateMetrics:
    def test_aggregate_empty(self):
        assert aggregate_metrics([]) == {}

    def test_aggregate_averages(self):
        rows = [
            {"groundedness": 1.0, "escalation": 0.0},
            {"groundedness": 0.5, "escalation": 1.0},
        ]
        agg = aggregate_metrics(rows)
        assert agg["groundedness"] == 0.75
        assert agg["escalation"] == 0.5
