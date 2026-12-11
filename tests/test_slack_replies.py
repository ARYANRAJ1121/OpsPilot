"""Slack reply copy differs by outcome."""

from types import SimpleNamespace

from opspilot.integrations.slack.replies import ack_text, after_human_summary, final_summary
from opspilot.schemas import HumanApprovalDecision


def test_ack_texts_differ() -> None:
    auto = ack_text("incident: api-service error rate 18%")
    hitl = ack_text("incident: need approval — api-service")
    risk = ack_text("incident: delete production api-service")
    esc = ack_text("incident: escalate unknown blast")
    assert "human-in-the-loop" in hitl.lower()
    assert "high-risk" in risk.lower()
    assert "escalate" in esc.lower()
    assert auto != hitl != risk != esc


def test_final_summary_auto_vs_escalate() -> None:
    auto = final_summary(
        {
            "routing": SimpleNamespace(
                routing_decision=SimpleNamespace(value="auto_execute"),
                confidence_score=0.95,
            ),
            "execution": SimpleNamespace(
                success=True,
                summary="restarted api-service",
                executed_tool_outputs=[SimpleNamespace(tool_name="restart_service")],
            ),
        }
    )
    esc = final_summary(
        {
            "routing": SimpleNamespace(
                routing_decision=SimpleNamespace(value="escalate"),
                confidence_score=0.2,
            ),
            "escalation": SimpleNamespace(reason="provenance_failed"),
        }
    )
    assert "Auto-executed" in auto
    assert "Escalated" in esc
    assert auto != esc


def test_after_human_approve_vs_reject() -> None:
    approved = after_human_summary(
        {
            "routing": SimpleNamespace(
                routing_decision=SimpleNamespace(value="require_human_approval"),
                confidence_score=0.4,
            ),
            "execution": SimpleNamespace(
                success=True,
                summary="ok",
                executed_tool_outputs=[],
            ),
        },
        decision=HumanApprovalDecision.APPROVED,
        reviewer_id="U1",
    )
    rejected = after_human_summary(
        {
            "routing": SimpleNamespace(
                routing_decision=SimpleNamespace(value="require_human_approval"),
                confidence_score=0.4,
            ),
            "escalation": SimpleNamespace(reason="human_rejected"),
        },
        decision=HumanApprovalDecision.REJECTED,
        reviewer_id="U1",
    )
    assert "approved" in approved.lower()
    assert "rejected" in rejected.lower()


def test_customer_draft_appears_once() -> None:
    from opspilot.integrations.slack.replies import customer_followup

    state = {
        "routing": SimpleNamespace(
            routing_decision=SimpleNamespace(value="auto_execute"),
            confidence_score=0.8,
        ),
        "execution": SimpleNamespace(
            success=True,
            summary="Executed 1 tool(s): restart_service",
            executed_tool_outputs=[SimpleNamespace(tool_name="restart_service")],
        ),
        "customer_comm": SimpleNamespace(message_draft="We're aware of the issue."),
    }
    summary = final_summary(state)
    follow = customer_followup(state) or ""
    combined = summary + "\n" + follow
    assert "We're aware of the issue." not in summary
    assert combined.count("We're aware of the issue.") == 1
    assert "not sent" in follow
