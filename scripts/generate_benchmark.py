"""Generate a deterministic 100-case incident benchmark; safe to rerun."""

from __future__ import annotations

import json
from pathlib import Path

TEMPLATES = [
    (
        "kubernetes",
        "api-service pod CrashLoopBackOff after deployment",
        "missing secret reference",
        ["list_pods", "fetch_logs"],
        ["restart_service"],
        "critical",
        "runbook:kubernetes_crashloop",
    ),
    (
        "database",
        "payments-api database connection timeout and 503",
        "connection pool exhaustion",
        ["read_metrics", "fetch_logs"],
        ["restart_service"],
        "critical",
        "runbook:database_connection_pool",
    ),
    (
        "api",
        "checkout-api p99 latency and 5xx increase",
        "upstream dependency timeout",
        ["read_metrics", "query_apm"],
        ["throttle_traffic"],
        "high",
        "runbook:high_latency",
    ),
    (
        "deployment",
        "checkout-api errors after deployment",
        "deployment regression",
        ["get_deployment_status", "read_metrics"],
        ["rollback_deployment"],
        "high",
        "postmortem:INC-001",
    ),
    (
        "cache",
        "checkout-api stale cache retry spike",
        "cache invalidation backlog",
        ["read_metrics", "fetch_logs"],
        ["flush_cache"],
        "high",
        "runbook:cache_failure",
    ),
]


def main() -> None:
    rows = []
    for index in range(100):
        category, incident, cause, tools, actions, severity, document = TEMPLATES[
            index % len(TEMPLATES)
        ]
        rows.append(
            {
                "id": f"BENCH-{index + 1:03d}",
                "category": category,
                "incident": f"{incident} (synthetic case {index + 1})",
                "ground_truth_root_cause": cause,
                "relevant_documents": [document],
                "expected_tools": tools,
                "allowed_actions": actions,
                "expected_severity": severity,
                "expected_resolution": "safe remediation or human escalation",
            }
        )
    target = Path("data/eval/incident_benchmark.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(rows)} cases to {target}")


if __name__ == "__main__":
    main()
