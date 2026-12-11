"""Kubernetes remediation mode, with kubectl replaced by a recording fake."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest

from opspilot.agents.execution import run_execution
from opspilot.config import reset_settings_cache
from opspilot.schemas import ActionProposal
from opspilot.tools import kubernetes
from opspilot.tools.executor import execute_tool
from opspilot.tools.kubernetes import ToolExecutionError

PODS = {"items": [
    {"metadata": {"name": "api-1"}, "status": {"phase": "Running", "containerStatuses": [
        {"restartCount": 0, "state": {"running": {}}}]}},
    {"metadata": {"name": "api-2"}, "status": {"phase": "Running", "containerStatuses": [
        {"restartCount": 7, "state": {"waiting": {"reason": "CrashLoopBackOff"}},
         "lastState": {"terminated": {"reason": "OOMKilled"}}}]}},
]}
DEPLOYMENT = {
    "spec": {"replicas": 3, "selector": {"matchLabels": {"app": "api"}},
             "template": {"spec": {"containers": [{"image": "reg/api:v2"}]}}},
    "status": {"readyReplicas": 2, "unavailableReplicas": 1, "conditions": [
        {"type": "Available", "status": "False"},
        {"type": "Progressing", "status": "False", "reason": "ProgressDeadlineExceeded"}]},
}
REPLICASETS = {"items": [
    {"metadata": {"annotations": {"deployment.kubernetes.io/revision": "1"}},
     "spec": {"template": {"spec": {"containers": [{"image": "reg/api:v1"}]}}}},
    {"metadata": {"annotations": {"deployment.kubernetes.io/revision": "2"}},
     "spec": {"template": {"spec": {"containers": [{"image": "reg/api:v2"}]}}}},
]}


@pytest.fixture
def kubectl(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    monkeypatch.setenv("OPSPILOT_REMEDIATION_MODE", "kubernetes")
    monkeypatch.setenv("OPSPILOT_K8S_NAMESPACE", "prod")
    reset_settings_cache()
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        args = cmd[1:]
        out, code, err = "", 0, ""
        if args[:2] == ["get", "pods"]:
            out = json.dumps(PODS)
        elif args[:3] == ["get", "deployment", "api"]:
            out = json.dumps(DEPLOYMENT)
        elif args[:2] == ["get", "deployment"]:
            code, err = 1, 'deployments.apps "ghost" not found'
        elif args[:2] == ["get", "replicasets"]:
            out = json.dumps(REPLICASETS)
        elif args[0] == "logs":
            out = "INFO ok\nERROR upstream responded 503\nINFO ok\n"
        else:
            out = "deployment.apps/api restarted (server dry run)\n"
        return subprocess.CompletedProcess(cmd, code, out, err)

    monkeypatch.setattr(kubernetes.subprocess, "run", fake_run)
    yield calls
    reset_settings_cache()


def test_list_pods_reads_crashloop(kubectl: list[list[str]]) -> None:
    out = execute_tool("list_pods", {"namespace": "production", "service": "api"})
    assert out.result["namespace"] == "prod"
    crash = [p for p in out.result["pods"] if p["status"] == "CrashLoopBackOff"]
    assert crash and crash[0]["restarts"] == 7 and crash[0]["reason"] == "OOMKilled"
    assert ["-l", "app=api"] == kubectl[0][kubectl[0].index("-l"):kubectl[0].index("-l") + 2]


def test_logs_and_deployment_status(kubectl: list[list[str]]) -> None:
    logs = execute_tool("fetch_logs", {"service": "api"})
    assert logs.result["total_errors_last_5m"] == 1
    status = execute_tool("get_deployment_status", {"service": "api"})
    assert status.result["rollout_status"] == "degraded"
    assert status.result["current_image"] == "reg/api:v2"
    assert status.result["previous_image"] == "reg/api:v1"
    desc = execute_tool("describe_service", {"service": "api"})
    assert desc.result["health"] == "degraded" and desc.result["version"] == "v2"


def test_writes_are_server_dry_run_by_default(kubectl: list[list[str]]) -> None:
    out = execute_tool("restart_service", {"service": "api"})
    assert "--dry-run=server" in kubectl[-1]
    assert kubectl[-1][1:4] == ["rollout", "restart", "deployment/api"]
    assert out.result["dry_run"] is True


def test_writes_go_live_only_when_allowed(
    kubectl: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPSPILOT_K8S_ALLOW_WRITES", "true")
    reset_settings_cache()
    out = execute_tool("scale_deployment", {"service": "api", "replicas": 4})
    assert "--dry-run=server" not in kubectl[-1]
    assert "--replicas=4" in kubectl[-1]
    assert out.result["dry_run"] is False


def test_high_risk_never_runs_live(kubectl: list[list[str]]) -> None:
    out = execute_tool("delete_resource", {"resource": "deployment/api"})
    assert kubectl == []  # kubectl never invoked
    assert out.result["live"] is False and out.result["dry_run"] is True


def test_metrics_report_unavailable_not_fake(kubectl: list[list[str]]) -> None:
    out = execute_tool("read_metrics", {"service": "api"})
    assert out.result["unavailable"] is True
    assert "error_rate_pct" not in out.result


def test_failed_read_degrades_failed_write_fails(kubectl: list[list[str]]) -> None:
    read = execute_tool("describe_service", {"service": "ghost"})
    assert read.result["unavailable"] is True and "not found" in read.result["error"]
    with pytest.raises(ToolExecutionError):
        kubernetes._name("api; rm -rf /", "service")


def test_execution_agent_records_live_failure(
    kubectl: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    from uuid import uuid4

    def boom(_: dict[str, Any]) -> dict[str, Any]:
        raise ToolExecutionError("forbidden: RBAC")

    monkeypatch.setitem(kubernetes.LIVE_TOOLS, "restart_service", boom)
    p = ActionProposal(tool_name="restart_service", parameters={"service": "api"},
                       evidence_refs=[uuid4()], rationale="t")
    result = run_execution(uuid4(), [p])
    assert result.success is False
    assert "RBAC" in result.summary
