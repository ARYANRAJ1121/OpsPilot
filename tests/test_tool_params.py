"""Tests for Pydantic tool-parameter validation."""

from __future__ import annotations

import pytest

from opspilot.tools.executor import clear_tool_overrides, execute_tool
from opspilot.tools.params import ToolParamValidationError, validate_tool_params


@pytest.fixture(autouse=True)
def _clean_overrides():
    clear_tool_overrides()
    yield
    clear_tool_overrides()


def test_validate_restart_defaults() -> None:
    out = validate_tool_params("restart_service", {})
    assert out["service"] == "unknown-service"
    assert out["target"] == "all-pods"


def test_validate_throttle_bounds() -> None:
    with pytest.raises(ToolParamValidationError):
        validate_tool_params("throttle_traffic", {"service": "api", "rate_pct": 0})


def test_validate_scale_replicas() -> None:
    out = validate_tool_params("scale_deployment", {"service": "api", "replicas": 5})
    assert out["replicas"] == 5


def test_execute_rejects_invalid_params() -> None:
    with pytest.raises(ToolParamValidationError):
        execute_tool("scale_deployment", {"service": "api", "replicas": -1})


def test_execute_normalizes_params() -> None:
    out = execute_tool("restart_service", {"service": "billing"})
    assert out.parameters["service"] == "billing"
    assert out.parameters["target"] == "all-pods"


def test_unknown_override_tool_passthrough() -> None:
    # Not in TOOL_PARAM_MODELS — validation is a no-op pass-through
    params = validate_tool_params("custom_override_tool", {"x": 1})
    assert params == {"x": 1}
