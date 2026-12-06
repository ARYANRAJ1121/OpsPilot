"""Tests for opspilot.report — trace aggregation and CLI report."""

from __future__ import annotations

import json
from pathlib import Path

from opspilot.report import generate_report, list_trace_files, print_report_table


def _write_trace(trace_dir: Path, event_id: str, traces: list[dict]) -> None:
    path = trace_dir / f"incident-{event_id}.jsonl"
    with path.open("w", encoding="utf-8") as fh:
        for t in traces:
            fh.write(json.dumps(t) + "\n")


class TestListTraceFiles:
    def test_empty_dir(self, tmp_path):
        assert list_trace_files(tmp_path) == []

    def test_finds_jsonl(self, tmp_path):
        (tmp_path / "incident-abc.jsonl").write_text("{}\n")
        (tmp_path / "other.txt").write_text("ignore")
        files = list_trace_files(tmp_path)
        assert len(files) == 1
        assert files[0].name == "incident-abc.jsonl"


class TestGenerateReport:
    def test_empty_trace_dir(self, tmp_path):
        report = generate_report(tmp_path)
        assert report["incidents"] == 0
        assert report["completion_rate"] == 0.0

    def test_single_completed_incident(self, tmp_path):
        _write_trace(tmp_path, "evt-1", [
            {"event_id": "evt-1", "node_name": "ingestion", "latency_ms": 5.0},
            {"event_id": "evt-1", "node_name": "router", "latency_ms": 2.0},
            {"event_id": "evt-1", "node_name": "confidence_router", "latency_ms": 1.0,
             "output": {"routing_decision": "auto_execute"}},
            {"event_id": "evt-1", "node_name": "execution", "latency_ms": 10.0},
        ])
        report = generate_report(tmp_path)
        assert report["incidents"] == 1
        assert report["completion_rate"] == 1.0
        assert report["auto_execute_rate"] == 1.0
        assert report["hitl_rate"] == 0.0
        assert report["avg_steps"] == 4.0
        assert report["avg_latency_ms"] == 18.0

    def test_escalated_incident(self, tmp_path):
        _write_trace(tmp_path, "evt-2", [
            {"event_id": "evt-2", "node_name": "ingestion", "latency_ms": 3.0},
            {"event_id": "evt-2", "node_name": "escalate", "latency_ms": 1.0},
        ])
        report = generate_report(tmp_path)
        assert report["incidents"] == 1
        assert report["escalation_rate"] == 1.0
        assert report["completion_rate"] == 1.0

    def test_multiple_incidents(self, tmp_path):
        _write_trace(tmp_path, "evt-a", [
            {"event_id": "evt-a", "node_name": "execution", "latency_ms": 10.0},
        ])
        _write_trace(tmp_path, "evt-b", [
            {"event_id": "evt-b", "node_name": "escalate", "latency_ms": 5.0},
        ])
        report = generate_report(tmp_path)
        assert report["incidents"] == 2
        assert report["completion_rate"] == 1.0
        assert report["escalation_rate"] == 0.5
        assert report["avg_steps"] == 1.0

    def test_cost_aggregation(self, tmp_path):
        _write_trace(tmp_path, "evt-c", [
            {"event_id": "evt-c", "node_name": "execution", "latency_ms": 1.0,
             "extra": {"estimated_cost_usd": 0.0012}},
            {"event_id": "evt-c", "node_name": "execution", "latency_ms": 1.0,
             "extra": {"estimated_cost_usd": 0.0008}},
        ])
        report = generate_report(tmp_path)
        assert report["cost_estimate_usd"] == 0.002


class TestPrintReportTable:
    def test_prints_without_error(self, tmp_path, capsys):
        report = generate_report(tmp_path)
        print_report_table(report)
        captured = capsys.readouterr()
        assert "OpsPilot Trace Report" in captured.out
        assert "Incidents" in captured.out
