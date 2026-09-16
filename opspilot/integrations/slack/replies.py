"""Distinct Slack copy + Block Kit cards per routing outcome."""

from __future__ import annotations

from typing import Any

from opspilot.incident_intent import IncidentIntent, detect_incident_intent
from opspilot.schemas import HumanApprovalDecision

_POLL_STAGES = (
    "pulling runbooks",
    "collecting logs and metrics",
    "writing a diagnosis",
    "running provenance + policy gates",
)


def ack_text(alert: str) -> str:
    intent = detect_incident_intent(alert)
    if intent is IncidentIntent.REQUIRE_HITL:
        return (
            "*OpsPilot — human-in-the-loop path*\n"
            "I'll investigate, then pause for *Approve / Reject*. No writes until a human decides."
        )
    if intent is IncidentIntent.HIGH_RISK_HITL:
        return (
            "*OpsPilot — high-risk write detected*\n"
            "This looks destructive. Policy will require a human even if confidence is high."
        )
    if intent is IncidentIntent.ESCALATE:
        return (
            "*OpsPilot — escalate path*\n"
            "I'll gather evidence. If I cannot cite a safe action, I will escalate — not execute."
        )
    if intent is IncidentIntent.FLUSH_CACHE:
        return (
            "*OpsPilot — cache incident*\n"
            "Investigating a cache path. If gates pass I can auto-run a *reversible* flush."
        )
    return (
        "*OpsPilot on it*\n"
        "Triage started. Auto-execute only if provenance, policy, and confidence all pass."
    )


def poll_text(*, elapsed_s: int, tick: int) -> str:
    stage = _POLL_STAGES[tick % len(_POLL_STAGES)]
    return f"*OpsPilot still working* — {stage} _(updated {elapsed_s}s ago)_"


def waiting_approval_text() -> str:
    return "*Paused for HITL.* Use the buttons below. The graph is checkpointed — safe to wait."


def _routing_value(state: dict[str, Any]) -> str:
    routing = state.get("routing")
    if routing is None:
        return "unknown"
    decision = routing.routing_decision
    return decision.value if hasattr(decision, "value") else str(decision)


def _confidence(state: dict[str, Any]) -> str:
    routing = state.get("routing")
    if routing is None:
        return "n/a"
    return f"{routing.confidence_score:.2f}"


def _tools(state: dict[str, Any]) -> str:
    execution = state.get("execution")
    if execution is None:
        return "—"
    names = [t.tool_name for t in (execution.executed_tool_outputs or [])]
    return ", ".join(f"`{n}`" for n in names) or "—"


def _proposals_from_interrupt(state: dict[str, Any]) -> list[dict[str, Any]]:
    interrupt = state.get("__interrupt__") or []
    if not interrupt:
        return []
    first = interrupt[0]
    payload = first.value if hasattr(first, "value") else first
    if not isinstance(payload, dict):
        return []
    return list(payload.get("proposals") or [])


def _context_from_interrupt(state: dict[str, Any]) -> str:
    interrupt = state.get("__interrupt__") or []
    if not interrupt:
        return ""
    first = interrupt[0]
    payload = first.value if hasattr(first, "value") else first
    if not isinstance(payload, dict):
        return ""
    return str(payload.get("context_summary") or "")


def approval_prompt_text(state: dict[str, Any]) -> str:
    context = _context_from_interrupt(state)[:400]
    proposals = _proposals_from_interrupt(state)
    lines = "\n".join(
        f"• `{p.get('tool_name')}` `{p.get('parameters')}`" for p in proposals
    ) or "_(no proposals)_"
    why = "Policy and/or confidence require a human before any write."
    routing = _routing_value(state)
    return (
        f"*Human approval required* (`{routing}`, confidence `{_confidence(state)}`)\n"
        f"{why}\n\n"
        f"{context}\n\n"
        f"*Proposed actions (not executed yet):*\n{lines}"
    )


def approval_blocks(event_id: str, state: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": approval_prompt_text(state)},
        },
        {
            "type": "actions",
            "block_id": f"opspilot_approval_{event_id}",
            "elements": [
                {
                    "type": "button",
                    "action_id": "opspilot_approve",
                    "text": {"type": "plain_text", "text": "Approve & execute"},
                    "style": "primary",
                    "value": event_id,
                },
                {
                    "type": "button",
                    "action_id": "opspilot_reject",
                    "text": {"type": "plain_text", "text": "Reject & escalate"},
                    "style": "danger",
                    "value": event_id,
                },
                {
                    "type": "button",
                    "action_id": "opspilot_add_context",
                    "text": {"type": "plain_text", "text": "Add context"},
                    "value": event_id,
                },
            ],
        },
    ]


def final_summary(state: dict[str, Any]) -> str:
    routing = _routing_value(state)
    if state.get("escalation") is not None and not state.get("execution"):
        reason = state["escalation"].reason
        return (
            f"*Escalated — nothing executed*\n"
            f"Reason: `{reason}`\n"
            f"Routing: `{routing}` · confidence `{_confidence(state)}`\n"
            "A human should take this from here."
        )
    if state.get("execution") is not None:
        ex = state["execution"]
        ok = "succeeded" if ex.success else "failed"
        customer = ""
        if state.get("customer_comm") is not None:
            customer = f"\n\n*Customer draft:* {state['customer_comm'].message_draft}"
        return (
            f"*Auto-executed* ({ok})\n"
            f"{ex.summary}\n"
            f"Tools: {_tools(state)}\n"
            f"Routing: `{routing}` · confidence `{_confidence(state)}`"
            f"{customer}"
        )
    return (
        f"*OpsPilot finished*\n"
        f"Routing: `{routing}` · confidence `{_confidence(state)}`"
    )


def after_human_summary(
    state: dict[str, Any],
    *,
    decision: HumanApprovalDecision,
    reviewer_id: str,
) -> str:
    if decision is HumanApprovalDecision.APPROVED:
        lead = f"*HITL approved — executing.* Reviewer <@{reviewer_id}>."
        if state.get("execution") is not None:
            ex = state["execution"]
            return (
                f"{lead}\n{ex.summary}\n"
                f"Tools: {_tools(state)}\n"
                f"Confidence was `{_confidence(state)}`."
            )
        return f"{lead}\n{final_summary(state)}"
    reason = state["escalation"].reason if state.get("escalation") is not None else "rejected"
    return (
        f"*Human rejected — escalated.* Reviewer <@{reviewer_id}>.\n"
        f"Nothing was executed.\nReason: `{reason}`"
    )


def customer_followup(state: dict[str, Any]) -> str | None:
    comm = state.get("customer_comm")
    if comm is None:
        return None
    return (
        f"*Customer-comms draft* (not sent — forked off execution)\n"
        f">{comm.message_draft}"
    )
