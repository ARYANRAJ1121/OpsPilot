"""Incident intent keywords drive demo routing without bypassing gates."""

from opspilot.incident_intent import IncidentIntent, detect_incident_intent


def test_default_alert_is_auto() -> None:
    assert (
        detect_incident_intent("incident: api-service error rate 18%")
        is IncidentIntent.AUTO_REMEDIATE
    )


def test_hitl_keywords() -> None:
    assert (
        detect_incident_intent("incident: need approval — api down")
        is IncidentIntent.REQUIRE_HITL
    )
    assert detect_incident_intent("hitl: restart api") is IncidentIntent.REQUIRE_HITL


def test_high_risk_and_escalate() -> None:
    assert (
        detect_incident_intent("incident: delete production api")
        is IncidentIntent.HIGH_RISK_HITL
    )
    assert detect_incident_intent("incident: escalate unknown blast") is IncidentIntent.ESCALATE


def test_flush_cache() -> None:
    assert (
        detect_incident_intent("incident: flush cache on api-service")
        is IncidentIntent.FLUSH_CACHE
    )
