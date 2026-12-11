"""
Keyword intents so Slack/CLI demos hit different gated outcomes.

These never bypass provenance/policy. They only change *which* proposal
the heuristic planner emits (or whether it emits none).

Only the alert message itself is scanned. Sources such as Slack append
surrounding context (recent channel messages, thread history) after
CONTEXT_MARKER; that context is evidence for humans, not a command, so a
neighbouring "escalate" message must never steer this incident.
"""

from __future__ import annotations

from enum import StrEnum


class IncidentIntent(StrEnum):
    AUTO_REMEDIATE = "auto_remediate"
    REQUIRE_HITL = "require_hitl"
    HIGH_RISK_HITL = "high_risk_hitl"
    ESCALATE = "escalate"
    FLUSH_CACHE = "flush_cache"


CONTEXT_MARKER = "--- context (not part of the alert) ---"


def alert_text_only(text: str) -> str:
    """Return the alert itself, without any appended source context."""
    return (text or "").split(CONTEXT_MARKER, 1)[0]


def detect_incident_intent(text: str) -> IncidentIntent:
    t = alert_text_only(text).lower()
    if any(
        needle in t
        for needle in (
            "escalate",
            "page oncall",
            "page the oncall",
            "unknown blast",
            "no safe action",
        )
    ):
        return IncidentIntent.ESCALATE
    if any(
        needle in t
        for needle in (
            "delete ",
            "drop production",
            "wipe ",
            "teardown",
            "destroy ",
        )
    ):
        return IncidentIntent.HIGH_RISK_HITL
    if any(
        needle in t
        for needle in (
            "hitl",
            "need approval",
            "human approval",
            "require human",
            "ask a human",
        )
    ):
        return IncidentIntent.REQUIRE_HITL
    if "flush cache" in t or "cache miss" in t:
        return IncidentIntent.FLUSH_CACHE
    return IncidentIntent.AUTO_REMEDIATE
