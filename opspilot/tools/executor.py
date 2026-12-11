"""
Remediation tool executor.

Modes (OPSPILOT_REMEDIATION_MODE):
  simulated  — deterministic fake results ($0, default)
  dry_run    — simulated, result marked dry_run=True
  kubernetes — live cluster via kubectl (see tools/kubernetes.py); writes
               are server-side dry runs unless OPSPILOT_K8S_ALLOW_WRITES=true,
               and high-risk tools never run live

Custom implementations (Prometheus, cloud APIs) plug in through
``register_tool_override`` and take precedence in every mode.

All tool calls are Pydantic-validated before execution.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import structlog

from opspilot.config import get_settings
from opspilot.policy_engine import TOOL_TIER_REGISTRY
from opspilot.schemas import ToolOutput, ToolPermissionTier
from opspilot.tools import kubernetes, simulated
from opspilot.tools.kubernetes import ToolExecutionError
from opspilot.tools.params import ToolParamValidationError, validate_tool_params
from opspilot.tracing import trace_span

log = structlog.get_logger(__name__)

ToolFn = Callable[[dict[str, Any]], dict[str, Any]]

_OVERRIDES: dict[str, ToolFn] = {}


def register_tool_override(tool_name: str, fn: ToolFn) -> None:
    """Register a real (or custom) tool implementation by name."""
    _OVERRIDES[tool_name] = fn
    log.info("executor.override_registered", tool_name=tool_name)


def clear_tool_overrides() -> None:
    _OVERRIDES.clear()


def execute_tool(tool_name: str, parameters: dict[str, Any]) -> ToolOutput:
    """
    Execute a tool under the configured remediation mode.

    Raises ToolExecutionError when a live write fails, so the execution
    agent records a failure instead of claiming success.
    """
    settings = get_settings()
    mode = settings.remediation_mode

    try:
        params = validate_tool_params(tool_name, parameters or {})
    except ToolParamValidationError as exc:
        log.warning(
            "tool.param_validation_failed",
            tool_name=tool_name,
            errors=exc.errors,
        )
        raise

    with trace_span(
        "tool.execute",
        metadata={"tool_name": tool_name, "mode": mode, "parameters": params},
    ):
        if tool_name in _OVERRIDES:
            log.info(
                "tool.execute",
                tool_name=tool_name,
                mode="override",
                parameters=params,
            )
            result = _OVERRIDES[tool_name](params)
            return ToolOutput(tool_name=tool_name, parameters=params, result=result)

        if mode == "kubernetes":
            return _execute_kubernetes(tool_name, params)

        if tool_name not in simulated.SIMULATED_TOOLS:
            raise KeyError(
                f"Unknown tool '{tool_name}'. "
                f"Available: {sorted(simulated.SIMULATED_TOOLS)} "
                f"(or register_tool_override)"
            )

        log.info("tool.execute", tool_name=tool_name, mode=mode, parameters=params)
        result = dict(simulated.SIMULATED_TOOLS[tool_name](params))
        if mode == "dry_run":
            result = {**result, "dry_run": True, "would_execute": True}
        log.info("tool.result", tool_name=tool_name, mode=mode)
        return ToolOutput(tool_name=tool_name, parameters=params, result=result)


def _execute_kubernetes(tool_name: str, params: dict[str, Any]) -> ToolOutput:
    tier = TOOL_TIER_REGISTRY.get(tool_name, ToolPermissionTier.HIGH_RISK_WRITE)
    live = kubernetes.LIVE_TOOLS.get(tool_name)
    if live is None:
        if tool_name not in simulated.SIMULATED_TOOLS:
            raise KeyError(f"Unknown tool '{tool_name}'")
        # No live implementation (or high-risk): never touch the cluster.
        log.info("tool.execute", tool_name=tool_name, mode="kubernetes:not_live")
        result = {
            **simulated.SIMULATED_TOOLS[tool_name](params),
            "dry_run": True,
            "live": False,
            "reason": "no live kubernetes implementation; recorded as dry run",
        }
        return ToolOutput(tool_name=tool_name, parameters=params, result=result)

    log.info("tool.execute", tool_name=tool_name, mode="kubernetes", parameters=params)
    try:
        result = live(params)
    except ToolExecutionError as exc:
        log.warning("tool.live_failed", tool_name=tool_name, error=str(exc))
        if tier is ToolPermissionTier.READ_ONLY:
            # Investigation keeps going with what it could observe.
            result = {"service": params.get("service"), "unavailable": True,
                      "error": str(exc), "live": True}
        else:
            raise
    log.info("tool.result", tool_name=tool_name, mode="kubernetes")
    return ToolOutput(tool_name=tool_name, parameters=params, result=result)
