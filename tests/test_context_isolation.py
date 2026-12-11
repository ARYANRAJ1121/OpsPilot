"""Channel context must never steer an incident's outcome.

Regression: a crashloop alert posted in Slack escalated because the previous
channel message ("incident: escalate - unknown blast radius ...") was appended
as context and the keyword-intent detector scanned it.
"""

from __future__ import annotations

from opspilot.graph import run_incident
from opspilot.incident_intent import (
    CONTEXT_MARKER,
    IncidentIntent,
    alert_text_only,
    detect_incident_intent,
)
from opspilot.integrations.slack.models import SlackIncidentContext
from opspilot.schemas import IncidentEvent, IncidentSource, RoutingDecision

ALERT = "ALERT: api-service error rate 18%, pods crashlooping"
NEIGHBOURS = [
    {"user": "U1", "text": "incident: escalate - unknown blast radius on checkout-api"},
    {"user": "U2", "text": "incident: delete production api-service"},
    {"user": "U3", "text": "incident: need approval - something else"},
]


def _slack_content(text: str) -> str:
    ctx = SlackIncidentContext(text=text, related_messages=NEIGHBOURS,
                               thread_history=NEIGHBOURS[:1])
    return ctx.triage_content()


def test_context_is_separated_from_alert() -> None:
    content = _slack_content(ALERT)
    assert CONTEXT_MARKER in content
    assert alert_text_only(content).strip() == ALERT
    assert "escalate" in content  # context is kept for humans and traces


def test_neighbour_keywords_do_not_set_intent() -> None:
    assert detect_incident_intent(_slack_content(ALERT)) is IncidentIntent.AUTO_REMEDIATE


def test_alert_keywords_still_work() -> None:
    content = _slack_content("incident: escalate - unknown blast radius on checkout-api")
    assert detect_incident_intent(content) is IncidentIntent.ESCALATE


def test_message_without_context_unchanged() -> None:
    ctx = SlackIncidentContext(text=ALERT, user_role="")
    assert CONTEXT_MARKER not in ctx.triage_content()


def test_pipeline_ignores_escalate_in_channel_context() -> None:
    event = IncidentEvent(source=IncidentSource.SLACK, content=_slack_content(ALERT))
    state = run_incident(event, persist=False)
    assert state.get("escalation") is None
    assert state["routing"].routing_decision is RoutingDecision.AUTO_EXECUTE
    assert state["execution"].success is True
