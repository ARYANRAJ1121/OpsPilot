"""
Pydantic parameter schemas for every OpsPilot tool.

``validate_tool_params`` is the single gate used by the executor before any
tool body runs — simulated, dry-run, or override.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class ToolParams(BaseModel):
    """Base: ignore unknown keys so LLM planners can be slightly verbose."""

    model_config = ConfigDict(extra="ignore")


class ServiceParams(ToolParams):
    service: str = "unknown-service"


class FetchLogsParams(ServiceParams):
    pass


class ReadMetricsParams(ServiceParams):
    pass


class DescribeServiceParams(ServiceParams):
    pass


class ListPodsParams(ToolParams):
    namespace: str = "default"
    service: str | None = None


class GetConfigParams(ToolParams):
    key: str = ""
    service: str | None = None


class SearchRunbookParams(ToolParams):
    query: str = ""
    service: str | None = None


class GetDeploymentStatusParams(ServiceParams):
    pass


class QueryApmParams(ServiceParams):
    pass


class RestartServiceParams(ServiceParams):
    target: str = "all-pods"


class ToggleFeatureFlagParams(ToolParams):
    flag: str = ""
    enabled: bool = False
    service: str | None = None


class FlushCacheParams(ToolParams):
    cache: str = "default"
    service: str | None = None


class ScaleDeploymentParams(ServiceParams):
    replicas: int = Field(default=3, ge=0, le=100)


class RollbackDeploymentParams(ServiceParams):
    pass


class DisableEndpointParams(ToolParams):
    endpoint: str = ""
    fallback: str = "maintenance-page"
    service: str | None = None


class ThrottleTrafficParams(ServiceParams):
    rate_pct: int = Field(default=50, ge=1, le=100)


class RunDbMigrationParams(ToolParams):
    migration_id: str = ""
    service: str | None = None


class DeleteResourceParams(ToolParams):
    resource: str = ""
    service: str | None = None


class RotateSecretParams(ToolParams):
    secret_name: str = ""
    service: str | None = None


class TeardownInfraParams(ToolParams):
    stack: str = ""
    service: str | None = None


class ModifyIamPolicyParams(ToolParams):
    policy_name: str = ""
    service: str | None = None


class WipeQueueParams(ToolParams):
    queue: str = ""
    service: str | None = None


class ForceFailoverParams(ServiceParams):
    target_region: str = "us-east-1"


TOOL_PARAM_MODELS: dict[str, type[ToolParams]] = {
    "fetch_logs": FetchLogsParams,
    "read_metrics": ReadMetricsParams,
    "describe_service": DescribeServiceParams,
    "list_pods": ListPodsParams,
    "get_config": GetConfigParams,
    "search_runbook": SearchRunbookParams,
    "get_deployment_status": GetDeploymentStatusParams,
    "query_apm": QueryApmParams,
    "restart_service": RestartServiceParams,
    "toggle_feature_flag": ToggleFeatureFlagParams,
    "flush_cache": FlushCacheParams,
    "scale_deployment": ScaleDeploymentParams,
    "rollback_deployment": RollbackDeploymentParams,
    "disable_endpoint": DisableEndpointParams,
    "throttle_traffic": ThrottleTrafficParams,
    "run_db_migration": RunDbMigrationParams,
    "delete_resource": DeleteResourceParams,
    "rotate_secret": RotateSecretParams,
    "teardown_infra": TeardownInfraParams,
    "modify_iam_policy": ModifyIamPolicyParams,
    "wipe_queue": WipeQueueParams,
    "force_failover": ForceFailoverParams,
}


class ToolParamValidationError(ValueError):
    """Raised when tool parameters fail Pydantic validation."""

    def __init__(self, tool_name: str, errors: list[dict[str, Any]]) -> None:
        self.tool_name = tool_name
        self.errors = errors
        super().__init__(f"Invalid parameters for tool '{tool_name}': {errors}")


def validate_tool_params(tool_name: str, parameters: dict[str, Any]) -> dict[str, Any]:
    """
    Validate and normalize tool parameters.

    Unknown tools (overrides not in the registry) pass through unchanged.
    Known tools must satisfy their Pydantic schema.
    """
    model_cls = TOOL_PARAM_MODELS.get(tool_name)
    if model_cls is None:
        return dict(parameters)

    try:
        return model_cls.model_validate(parameters or {}).model_dump()
    except ValidationError as exc:
        raise ToolParamValidationError(
            tool_name, [dict(err) for err in exc.errors()]
        ) from exc
