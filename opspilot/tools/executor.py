"""
Remediation tool executor.

$0 / free mode uses simulated (or dry-run) implementations only.
Real cloud remediations are intentionally out of scope; plug them in via
``register_tool_override`` when you are ready to leave free tier.

All tool calls are Pydantic-validated before execution.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import structlog

from opspilot.config import get_settings
from opspilot.schemas import ToolOutput
from opspilot.tools import simulated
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

    Modes:
      simulated — fake deterministic results (default, $0)
      dry_run   — same as simulated, result marked dry_run=True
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
