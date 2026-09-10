"""Tests for the decision-gating eval suite."""

from __future__ import annotations

from opspilot.gate_eval import run_gate_eval_suite


def test_gate_eval_suite_passes() -> None:
    report = run_gate_eval_suite()
    assert report["failed"] == 0, report["results"]
    assert report["passed"] == report["total"]
    assert report["total"] >= 8
