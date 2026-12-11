"""
Live Kubernetes tools (``OPSPILOT_REMEDIATION_MODE=kubernetes``).

Talks to the cluster in the current kubeconfig through ``kubectl``, run as an
argument list (never a shell) with a timeout. Every name is validated as a
Kubernetes DNS-1123 label before it reaches the command line.

Safety model, on top of the gates that already ran:

* Read-only tools run live against the cluster.
* Reversible writes (restart, scale, rollback) run with
  ``--dry-run=server`` unless ``OPSPILOT_K8S_ALLOW_WRITES=true``. The API
  server still validates and admits the change, so a dry run proves the
  action would succeed without changing anything.
* High-risk tools and writes with no live implementation are never executed
  live; they return a dry-run record so the incident trail stays complete.
* Read tools with no live source (metrics, APM) report ``unavailable``
  instead of fake data, so diagnosis confidence drops and a human decides.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from typing import Any

import structlog

from opspilot.config import get_settings

log = structlog.get_logger(__name__)

_DNS_LABEL = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
_ERROR_MARKERS = ("error", "exception", "fatal", "panic", "timeout", " 502", " 503", " 504")


class ToolExecutionError(RuntimeError):
    """A live tool call failed; the execution agent records it as a failure."""


def _name(value: Any, what: str) -> str:
    text = str(value or "").strip().lower()
    if not _DNS_LABEL.match(text):
        raise ToolExecutionError(f"invalid {what} {value!r}: must be a Kubernetes DNS label")
    return text


def _kubectl(*args: str, timeout: float = 20.0) -> str:
    s = get_settings()
    cmd = [s.k8s_kubectl, *args]
    if s.k8s_context:
        cmd += ["--context", s.k8s_context]
    log.info("k8s.kubectl", args=list(args))
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError as exc:
        raise ToolExecutionError(f"kubectl not found at {s.k8s_kubectl!r}") from exc
    except subprocess.TimeoutExpired as exc:
        raise ToolExecutionError(f"kubectl timed out after {timeout:.0f}s") from exc
    if proc.returncode != 0:
        raise ToolExecutionError((proc.stderr or proc.stdout).strip()[:500] or "kubectl failed")
    return proc.stdout


def _get_json(*args: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(_kubectl(*args, "-o", "json"))
    return data


def _ns(params: dict[str, Any]) -> str:
    raw = params.get("namespace")
    if raw in (None, "", "default", "production"):
        raw = get_settings().k8s_namespace
    return _name(raw, "namespace")


def _write_flags() -> list[str]:
    return [] if get_settings().k8s_allow_writes else ["--dry-run=server"]


def _write_result(service: str, action: str, output: str) -> dict[str, Any]:
    dry = not get_settings().k8s_allow_writes
    return {
        "service": service,
        "status": f"{action}_validated_dry_run" if dry else f"{action}_initiated",
        "dry_run": dry,
        "live": True,
        "kubectl_output": output.strip()[:300],
    }


# --- read-only --------------------------------------------------------------


def _pod_status(pod: dict[str, Any]) -> tuple[str, int, str]:
    statuses = pod.get("status", {}).get("containerStatuses", []) or []
    restarts = sum(int(c.get("restartCount", 0)) for c in statuses)
    for c in statuses:
        waiting = (c.get("state") or {}).get("waiting") or {}
        if waiting.get("reason"):
            last = (c.get("lastState") or {}).get("terminated") or {}
            return str(waiting["reason"]), restarts, str(last.get("reason", ""))
    return str(pod.get("status", {}).get("phase", "Unknown")), restarts, ""


def list_pods(params: dict[str, Any]) -> dict[str, Any]:
    ns = _ns(params)
    args = ["get", "pods", "-n", ns]
    if params.get("service"):
        args += ["-l", f"{get_settings().k8s_label_key}={_name(params['service'], 'service')}"]
    items = _get_json(*args).get("items", [])
    pods = []
    for pod in items:
        status, restarts, reason = _pod_status(pod)
        pods.append({"name": pod["metadata"]["name"], "status": status,
                     "restarts": restarts, "reason": reason})
    return {"namespace": ns, "pods": pods, "live": True}


def fetch_logs(params: dict[str, Any]) -> dict[str, Any]:
    ns, svc = _ns(params), _name(params.get("service"), "service")
    out = _kubectl("logs", f"deployment/{svc}", "-n", ns, "--since=5m",
                   "--tail=500", "--all-containers=true")
    lines = [line for line in out.splitlines() if line.strip()]
    errors = [line for line in lines if any(m in line.lower() for m in _ERROR_MARKERS)]
    return {"service": svc, "lines": (errors or lines)[-50:],
            "total_errors_last_5m": len(errors), "live": True}


def _deployment(params: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    ns, svc = _ns(params), _name(params.get("service"), "service")
    return ns, svc, _get_json("get", "deployment", svc, "-n", ns)


def describe_service(params: dict[str, Any]) -> dict[str, Any]:
    _, svc, dep = _deployment(params)
    desired = int(dep.get("spec", {}).get("replicas", 0))
    st = dep.get("status", {})
    ready = int(st.get("readyReplicas", 0))
    containers = dep.get("spec", {}).get("template", {}).get("spec", {}).get("containers", [])
    image = containers[0].get("image", "") if containers else ""
    return {
        "service": svc,
        "version": image.rsplit(":", 1)[-1] if ":" in image else image,
        "replicas": {"desired": desired, "ready": ready,
                     "unavailable": int(st.get("unavailableReplicas", max(desired - ready, 0)))},
        "health": "healthy" if desired and ready >= desired else "degraded",
        "live": True,
    }


def get_deployment_status(params: dict[str, Any]) -> dict[str, Any]:
    ns, svc, dep = _deployment(params)
    conditions = {c.get("type"): c for c in dep.get("status", {}).get("conditions", []) or []}
    progressing = conditions.get("Progressing", {})
    available = conditions.get("Available", {})
    exceeded = progressing.get("reason") == "ProgressDeadlineExceeded"
    healthy = available.get("status") == "True" and not exceeded
    selector = dep.get("spec", {}).get("selector", {}).get("matchLabels", {}) or {}
    current = previous = ""
    if selector:
        label = ",".join(f"{k}={v}" for k, v in selector.items())
        sets = _get_json("get", "replicasets", "-n", ns, "-l", label).get("items", [])

        def revision(rs: dict[str, Any]) -> int:
            ann = rs.get("metadata", {}).get("annotations", {}) or {}
            return int(ann.get("deployment.kubernetes.io/revision", 0))

        images = []
        for rs in sorted(sets, key=revision, reverse=True):
            cs = rs.get("spec", {}).get("template", {}).get("spec", {}).get("containers", [])
            images.append(cs[0].get("image", "") if cs else "")
        current = images[0] if images else ""
        previous = images[1] if len(images) > 1 else current
    return {"service": svc, "rollout_status": "complete" if healthy else "degraded",
            "current_image": current, "previous_image": previous,
            "progress_deadline_exceeded": exceeded, "live": True}


def _unavailable(tool: str, hint: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def fn(params: dict[str, Any]) -> dict[str, Any]:
        return {"service": params.get("service"), "unavailable": True,
                "reason": f"{tool} has no live source in kubernetes mode; {hint}", "live": True}
    return fn


# --- reversible writes ------------------------------------------------------


def restart_service(params: dict[str, Any]) -> dict[str, Any]:
    ns, svc = _ns(params), _name(params.get("service"), "service")
    out = _kubectl("rollout", "restart", f"deployment/{svc}", "-n", ns, *_write_flags())
    return _write_result(svc, "restart", out)


def scale_deployment(params: dict[str, Any]) -> dict[str, Any]:
    ns, svc = _ns(params), _name(params.get("service"), "service")
    replicas = int(params.get("replicas", 1))
    out = _kubectl("scale", f"deployment/{svc}", f"--replicas={replicas}", "-n", ns,
                   *_write_flags())
    return {**_write_result(svc, "scale", out), "new_replicas": replicas}


def rollback_deployment(params: dict[str, Any]) -> dict[str, Any]:
    ns, svc = _ns(params), _name(params.get("service"), "service")
    out = _kubectl("rollout", "undo", f"deployment/{svc}", "-n", ns, *_write_flags())
    return _write_result(svc, "rollback", out)


LIVE_TOOLS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "list_pods": list_pods,
    "fetch_logs": fetch_logs,
    "describe_service": describe_service,
    "get_deployment_status": get_deployment_status,
    "read_metrics": _unavailable("read_metrics", "connect Prometheus via register_tool_override"),
    "query_apm": _unavailable("query_apm", "connect your APM via register_tool_override"),
    "restart_service": restart_service,
    "scale_deployment": scale_deployment,
    "rollback_deployment": rollback_deployment,
}
