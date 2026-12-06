"""
Post-hoc report generator from JSONL trace files.

Reads all ``incident-*.jsonl`` files in the trace directory and computes
aggregate statistics.  Invoked via ``opspilot eval --report``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from opspilot.config import get_settings
from opspilot.trace_store import read_traces


def list_trace_files(trace_dir: Path | None = None) -> list[Path]:
    """Return all incident JSONL files, sorted oldest-first."""
    base = trace_dir or get_settings().trace_dir
    if not base.exists():
        return []
    return sorted(base.glob("incident-*.jsonl"), key=lambda p: p.stat().st_mtime)


def generate_report(trace_dir: Path | None = None) -> dict[str, Any]:
    """Aggregate statistics across all persisted incident traces."""
    files = list_trace_files(trace_dir)
    if not files:
        return {
            "incidents": 0,
            "completion_rate": 0.0,
            "avg_steps": 0.0,
            "escalation_rate": 0.0,
            "auto_execute_rate": 0.0,
            "hitl_rate": 0.0,
            "avg_latency_ms": 0.0,
            "cost_estimate_usd": 0.0,
        }

    total = len(files)
    completed = 0
    escalated = 0
    auto_executed = 0
    hitl = 0
    all_steps: list[int] = []
    all_latency: list[float] = []
    total_cost = 0.0

    for path in files:
        try:
            traces = read_traces(path)
        except Exception:
            continue

        all_steps.append(len(traces))

        # Sum latencies for this incident
        incident_latency = sum(
            float(t.get("latency_ms", 0)) for t in traces
        )
        all_latency.append(incident_latency)

        # Cost: sum any estimated_cost_usd from extras
        for t in traces:
            extra = t.get("extra") or {}
            total_cost += float(extra.get("estimated_cost_usd", 0))

        # Determine terminal state from trace node names
        node_names = {t.get("node_name", "") for t in traces}

        if "execution" in node_names or "escalate" in node_names:
            completed += 1
        if "escalate" in node_names:
            escalated += 1

        # Check routing decision from confidence_router trace output
        for t in traces:
            if t.get("node_name") == "confidence_router":
                output = t.get("output") or {}
                decision = output.get("routing_decision", "")
                if decision == "auto_execute":
                    auto_executed += 1
                elif decision == "require_human_approval":
                    hitl += 1
                break

    return {
        "incidents": total,
        "completion_rate": round(completed / total, 4) if total else 0.0,
        "avg_steps": round(sum(all_steps) / total, 2) if total else 0.0,
        "escalation_rate": round(escalated / total, 4) if total else 0.0,
        "auto_execute_rate": round(auto_executed / total, 4) if total else 0.0,
        "hitl_rate": round(hitl / total, 4) if total else 0.0,
        "avg_latency_ms": round(sum(all_latency) / total, 2) if total else 0.0,
        "cost_estimate_usd": round(total_cost, 6),
    }


def print_report_table(report: dict[str, Any]) -> None:
    """Print a clean, aligned CLI summary table."""
    print()
    print("┌─────────────────────────────────────────┐")
    print("│       OpsPilot Trace Report              │")
    print("├─────────────────────┬───────────────────┤")

    rows = [
        ("Incidents", str(report["incidents"])),
        ("Completion Rate", f"{report['completion_rate']:.1%}"),
        ("Avg Steps", f"{report['avg_steps']:.1f}"),
        ("Escalation Rate", f"{report['escalation_rate']:.1%}"),
        ("Auto-Execute Rate", f"{report['auto_execute_rate']:.1%}"),
        ("HITL Rate", f"{report['hitl_rate']:.1%}"),
        ("Avg Latency (ms)", f"{report['avg_latency_ms']:.1f}"),
        ("Cost Estimate ($)", f"${report['cost_estimate_usd']:.4f}"),
    ]

    for label, value in rows:
        print(f"│ {label:<19} │ {value:>17} │")

    print("└─────────────────────┴───────────────────┘")
    print()
