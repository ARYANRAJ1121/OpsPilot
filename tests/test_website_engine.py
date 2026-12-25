"""The website demo must decide exactly what the Python engine decides."""

from __future__ import annotations

import importlib.util
import itertools
import json
import random
import shutil
import subprocess
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from opspilot.agents._parsing import infer_service_name
from opspilot.agents.action_planner import run_action_planner
from opspilot.agents.evidence_diagnosis import run_evidence_diagnosis
from opspilot.agents.ingestion import run_ingestion
from opspilot.agents.router import run_router
from opspilot.confidence_router import run_confidence_router
from opspilot.integrations.slack.parsing import extract_incident_keywords
from opspilot.policy_engine import TOOL_TIER_REGISTRY, run_policy_engine
from opspilot.provenance_gate import check_provenance
from opspilot.rag import HybridRetriever
from opspilot.schemas import (
    ActionPlannerOutput,
    ActionProposal,
    IncidentEvent,
    IncidentSource,
    InvestigationOutput,
    KnowledgeRetrievalOutput,
    ToolOutput,
)

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "website"
NODE = shutil.which("node")

ALERTS = [
    "🚨 api-service error rate 18%, pods crashlooping",
    ":rotating_light: payment-service pods crashlooping",
    "ALERT: checkout-api 5xx after deploy, need approval",
    "incident: delete production api-service",
    "incident: escalate - unknown blast radius on checkout-api",
    "ALERT: cache miss storm on catalog-service",
    "sev1 disk full on worker nodes",
    "P0 outage, everything is down",
    "alert: certificate expiry on edge gateway",
    "anyone up for lunch?",
]
OVERRIDES: list[dict[str, Any] | None] = [
    None,
    {"tool": "scale_deployment", "params": {"service": "api-service", "replicas": 0}},
    {"tool": "scale_deployment", "params": {"service": "api-service", "replicas": 101}},
    {"tool": "scale_deployment", "params": {"service": "api-service", "replicas": 6}},
    {"tool": "throttle_traffic", "params": {"service": "api-service", "rate_pct": 50}},
    {"tool": "throttle_traffic", "params": {"service": "api-service", "rate_pct": 51}},
    {"tool": "throttle_traffic", "params": {"service": "api-service", "rate_pct": 0}},
    {"tool": "disable_endpoint", "params": {"endpoint": "/checkout"}},
    {"tool": "disable_endpoint", "params": {"endpoint": "/beta-search"}},
    {"tool": "disable_endpoint", "params": {}},
    {"tool": "rollback_deployment", "params": {"service": "api-service"}},
    {"tool": "rollback_deployment", "params": {"service": "auth-service"}},
    {"tool": "drop_all_tables", "params": {}},
    {"tool": "rotate_secret", "params": {"secret_name": "db"}},
]


def _cases() -> list[dict[str, Any]]:
    rng = random.Random(7)
    cases = []
    for alert, override, forged in itertools.product(ALERTS, OVERRIDES, (False, True)):
        for _ in range(4):
            cases.append({
                "alert": alert,
                "opts": {"proposal": override, "forged": forged},
                "world": {
                    "crashed": rng.randint(0, 3),
                    "restarts": rng.choice([1, 4, 5, 8]),
                    "errorRate": rng.choice([0.5, 9.9, 10, 18.3, 42]),
                    "p99": rng.choice([300, 1999, 2000, 4200]),
                    "cpu": rng.choice([30, 59, 72, 85, 88.1, 97]),
                    "memory": rng.choice([40, 69, 74.5, 90, 95]),
                    "upstream": rng.random() < 0.5,
                    "badDeploy": rng.random() < 0.5,
                },
            })
    return cases


def _node(script: str, payload: Any) -> Any:
    assert NODE is not None
    out = subprocess.run(
        [NODE, "-e", script], input=json.dumps(payload), capture_output=True,
        encoding="utf-8", cwd=SITE, timeout=120, check=True,
    )
    return json.loads(out.stdout)


_PRELUDE = """
global.OpsPilot = require('./engine.js');
require('vm').runInThisContext(require('fs').readFileSync('./corpus.js', 'utf8'));
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
"""


def _python_decision(case: dict[str, Any], js: dict[str, Any]) -> dict[str, Any]:
    event = IncidentEvent(source=IncidentSource.SLACK, content=case["alert"])
    ingestion = run_ingestion(event)
    router = run_router(ingestion)
    tools = {
        o["id"]: ToolOutput(tool_name=o["tool"], parameters={}, result=o["result"])
        for o in js["outputs"]
    }
    *found, kb = tools.values()
    investigation = InvestigationOutput(
        event_id=event.event_id, tool_outputs=found, findings_summary="x"
    )
    knowledge = KnowledgeRetrievalOutput(
        event_id=event.event_id, tool_outputs=[kb], articles_summary="x"
    )
    diagnosis = run_evidence_diagnosis(
        investigation, knowledge, ingestion_text=ingestion.normalized_body
    )
    planned = run_action_planner(ingestion, investigation, knowledge, diagnosis)
    proposals = planned.proposals
    if case["opts"]["proposal"]:
        proposals = [ActionProposal(
            tool_name=case["opts"]["proposal"]["tool"],
            parameters=case["opts"]["proposal"]["params"],
            evidence_refs=[tools["E2"].tool_output_id, tools["E4"].tool_output_id],
            rationale="x",
        )]
    if case["opts"]["forged"]:
        proposals = [
            p.model_copy(update={"evidence_refs": [tools["E2"].tool_output_id, uuid4()]})
            for p in proposals
        ]
    provenance = check_provenance(
        ActionPlannerOutput(event_id=event.event_id, proposals=proposals), list(tools.values())
    )
    policy = run_policy_engine(provenance, event.event_id)
    routed = run_confidence_router(
        event.event_id, diagnosis.confidence_score, provenance, policy
    )
    return {
        "service": infer_service_name(case["alert"]),
        "severity": router.severity.value,
        "confidence": diagnosis.confidence_score,
        "causes": sorted(h.confidence for h in diagnosis.hypotheses or []),
        "tools": [p.tool_name for p in proposals],
        "tiers": [d.permission_tier.value for d in policy.decisions],
        "decision": routed.routing_decision.value,
    }


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_site_engine_matches_python() -> None:
    cases = _cases()
    results = _node(
        _PRELUDE + "console.log(JSON.stringify("
        "input.map((c) => OpsPilot.run(c.alert, c.world, c.opts))));",
        cases,
    )
    decisions = set()
    for case, js in zip(cases, results, strict=True):
        if js.get("ignored"):
            assert extract_incident_keywords(case["alert"]) == []
            decisions.add("ignored")
            continue
        assert js["keywords"] == extract_incident_keywords(case["alert"])
        assert {
            "service": js["service"],
            "severity": js["severity"],
            "confidence": js["diagnosis"]["confidence"],
            "causes": sorted(c["confidence"] for c in js["diagnosis"]["ranked"]),
            "tools": [p["tool"] for p in js["proposals"]],
            "tiers": [d["tier"] for d in js["policy"]["decisions"]],
            "decision": js["decision"],
        } == _python_decision(case, js), case
        decisions.add(js["decision"])
    assert decisions == {"ignored", "auto_execute", "require_human_approval", "escalate"}


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_site_retrieval_and_tiers_match_python() -> None:
    js = _node(
        _PRELUDE + "console.log(JSON.stringify({tiers: OpsPilot.TIERS,"
        "hits: input.map((q) => OpsPilot.retrieve(q).map((r) => r.rerank))}));",
        ALERTS,
    )
    assert js["tiers"] == {k: v.value for k, v in TOOL_TIER_REGISTRY.items()}
    retriever = HybridRetriever(ROOT / "data")
    for alert, scores in zip(ALERTS, js["hits"], strict=True):
        expected = [r.reranker_score for r in retriever.search(alert, top_k=5)[0]]
        # The first hit is what gets cited; lower ranks can swap on hash ties.
        assert scores[0] == pytest.approx(expected[0]), alert


def test_site_corpus_is_current() -> None:
    spec = importlib.util.spec_from_file_location(
        "build_site_corpus", ROOT / "scripts" / "build_site_corpus.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (SITE / "corpus.js").read_text(encoding="utf-8") == module.render()
