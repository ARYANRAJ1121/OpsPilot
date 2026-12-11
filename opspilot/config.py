"""
opspilot/config.py

Central runtime configuration. Values come from environment variables
(loaded from a local .env when present). Everything has a safe default so
the system runs fully offline with zero configuration.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover - dotenv is optional at runtime
    pass


@dataclass(frozen=True)
class Settings:
    """Immutable snapshot of runtime settings."""

    groq_api_key: str | None
    llm_model: str
    llm_temperature: float
    llm_enabled: bool
    confidence_auto_execute_threshold: float
    trace_dir: Path
    # Slack adapter
    slack_bot_token: str | None
    slack_signing_secret: str | None
    slack_app_token: str | None
    slack_allowed_channels: tuple[str, ...]
    slack_status_poll_seconds: float
    slack_ack_timeout_seconds: float
    slack_max_incidents_per_minute: int
    # Guardrails (deterministic always; optional Groq judge)
    guardrails_enabled: bool
    guardrails_llm: bool
    # LLM-driven tool selection / action planning
    llm_planning: bool
    llm_planning_model: str
    # Jira / GitHub webhook secrets
    jira_webhook_secret: str | None
    github_webhook_secret: str | None
    webhook_require_signatures: bool
    # Durable HITL / checkpoints
    checkpoint_backend: str  # "sqlite" | "memory"
    checkpoint_path: Path
    approval_queue_path: Path
    approval_api_token: str | None
    approval_ttl_seconds: int = 900
    # Dev-only escape hatch: serve the approvals API with no token. Default off,
    # so an unset token fails closed instead of exposing approve/reject.
    approvals_allow_unauthenticated: bool = False
    # Services whose writes always need a human (substring match on service).
    protected_services: tuple[str, ...] = ("payment", "billing", "auth", "database")
    # Remediation: simulated | dry_run ($0). Real cloud via register_tool_override.
    remediation_mode: str = "simulated"
    # kubernetes remediation mode (live cluster via kubectl)
    k8s_kubectl: str = "kubectl"
    k8s_context: str | None = None
    k8s_namespace: str = "default"
    k8s_label_key: str = "app"
    # False: writes run with --dry-run=server (validated, nothing changes).
    k8s_allow_writes: bool = False
    tickets_webhook_secret: str | None = None
    logs_webhook_secret: str | None = None
    # Local tunnel only — skips Bolt request signature checks
    slack_skip_request_verification: bool = False
    # RAG critic loop in knowledge retrieval
    retrieval_critic_enabled: bool = True
    retrieval_threshold: float = 0.5
    rag_data_dir: Path = Path("data")
    rag_top_k: int = 5
    rag_embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    rag_reranker_model: str = "BAAI/bge-reranker-base"
    rag_vector_backend: str = "local"
    prompt_version: str = "2026-09-27"
    # Langfuse (optional observability)
    langfuse_enabled: bool = True
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_host: str = "https://cloud.langfuse.com"

    @property
    def llm_active(self) -> bool:
        """True only when an LLM is both enabled and has credentials."""
        return self.llm_enabled and bool(self.groq_api_key)

    @property
    def llm_planning_active(self) -> bool:
        """True when LLM-driven tool/action planning is enabled and usable."""
        return self.llm_active and self.llm_planning

    @property
    def slack_configured(self) -> bool:
        return bool(self.slack_bot_token and self.slack_signing_secret)

    @property
    def slack_socket_mode(self) -> bool:
        """True when Slack can push events over a websocket (no public URL)."""
        token = (self.slack_app_token or "").strip()
        return bool(self.slack_bot_token and token.startswith("xapp-"))

    @property
    def jira_configured(self) -> bool:
        return bool(self.jira_webhook_secret) or not self.webhook_require_signatures

    @property
    def github_configured(self) -> bool:
        return bool(self.github_webhook_secret) or not self.webhook_require_signatures

    @property
    def tickets_configured(self) -> bool:
        return bool(self.tickets_webhook_secret) or not self.webhook_require_signatures

    @property
    def logs_configured(self) -> bool:
        return bool(self.logs_webhook_secret) or not self.webhook_require_signatures

    @property
    def langfuse_active(self) -> bool:
        return (
            self.langfuse_enabled
            and bool(self.langfuse_public_key)
            and bool(self.langfuse_secret_key)
        )


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_str(name: str) -> str | None:
    raw = os.getenv(name)
    if raw is None:
        return None
    value = raw.strip()
    return value or None


def _env_csv(name: str) -> tuple[str, ...]:
    raw = os.getenv(name, "")
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    return tuple(parts)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load settings once and cache them for the process lifetime."""
    trace_dir = Path(os.getenv("OPSPILOT_TRACE_DIR", "trace_store")).expanduser()
    return Settings(
        groq_api_key=os.getenv("GROQ_API_KEY") or None,
        llm_model=os.getenv("OPSPILOT_LLM_MODEL", "openai/gpt-oss-20b"),
        llm_temperature=_env_float("OPSPILOT_LLM_TEMPERATURE", 0.1),
        llm_enabled=_env_bool("OPSPILOT_LLM_ENABLED", True),
        confidence_auto_execute_threshold=_env_float(
            "OPSPILOT_CONFIDENCE_THRESHOLD", 0.7
        ),
        trace_dir=trace_dir,
        slack_bot_token=_env_str("SLACK_BOT_TOKEN"),
        slack_signing_secret=_env_str("SLACK_SIGNING_SECRET"),
        slack_app_token=_env_str("SLACK_APP_TOKEN"),
        slack_allowed_channels=_env_csv("SLACK_ALLOWED_CHANNELS"),
        slack_status_poll_seconds=_env_float("SLACK_STATUS_POLL_SECONDS", 5.0),
        slack_ack_timeout_seconds=_env_float("SLACK_ACK_TIMEOUT_SECONDS", 3.0),
        slack_max_incidents_per_minute=_env_int("SLACK_MAX_INCIDENTS_PER_MINUTE", 30),
        guardrails_enabled=_env_bool("OPSPILOT_GUARDRAILS_ENABLED", True),
        guardrails_llm=_env_bool("OPSPILOT_GUARDRAILS_LLM", False),
        llm_planning=_env_bool("OPSPILOT_LLM_PLANNING", True),
        llm_planning_model=os.getenv(
            "OPSPILOT_LLM_PLANNING_MODEL", "openai/gpt-oss-20b"
        ),
        jira_webhook_secret=os.getenv("JIRA_WEBHOOK_SECRET") or None,
        github_webhook_secret=os.getenv("GITHUB_WEBHOOK_SECRET") or None,
        webhook_require_signatures=_env_bool(
            # Prefer signed webhooks. Set false explicitly for local unsigned smoke.
            "OPSPILOT_WEBHOOK_REQUIRE_SIGNATURES",
            True,
        ),
        checkpoint_backend=os.getenv("OPSPILOT_CHECKPOINT_BACKEND", "sqlite")
        .strip()
        .lower(),
        checkpoint_path=Path(
            os.getenv("OPSPILOT_CHECKPOINT_PATH", str(trace_dir / "checkpoints.sqlite"))
        ).expanduser(),
        approval_queue_path=Path(
            os.getenv(
                "OPSPILOT_APPROVAL_QUEUE_PATH",
                str(trace_dir / "pending_approvals.json"),
            )
        ).expanduser(),
        approval_api_token=os.getenv("OPSPILOT_APPROVAL_API_TOKEN") or None,
        protected_services=_env_csv("OPSPILOT_PROTECTED_SERVICES")
        or ("payment", "billing", "auth", "database"),
        approvals_allow_unauthenticated=_env_bool(
            "OPSPILOT_APPROVALS_ALLOW_UNAUTHENTICATED", False
        ),
        approval_ttl_seconds=_env_int("OPSPILOT_APPROVAL_TTL_SECONDS", 900),
        k8s_kubectl=os.getenv("OPSPILOT_KUBECTL", "kubectl"),
        k8s_context=_env_str("OPSPILOT_K8S_CONTEXT"),
        k8s_namespace=os.getenv("OPSPILOT_K8S_NAMESPACE", "default"),
        k8s_label_key=os.getenv("OPSPILOT_K8S_LABEL_KEY", "app"),
        k8s_allow_writes=_env_bool("OPSPILOT_K8S_ALLOW_WRITES", False),
        remediation_mode=os.getenv("OPSPILOT_REMEDIATION_MODE", "simulated")
        .strip()
        .lower(),
        tickets_webhook_secret=os.getenv("TICKETS_WEBHOOK_SECRET") or None,
        logs_webhook_secret=os.getenv("LOGS_WEBHOOK_SECRET") or None,
        slack_skip_request_verification=_env_bool(
            "OPSPILOT_SLACK_SKIP_REQUEST_VERIFICATION", False
        ),
        retrieval_critic_enabled=_env_bool(
            "OPSPILOT_RETRIEVAL_CRITIC_ENABLED", True
        ),
        retrieval_threshold=_env_float("OPSPILOT_RETRIEVAL_THRESHOLD", 0.5),
        rag_data_dir=Path(os.getenv("OPSPILOT_RAG_DATA_DIR", "data")).expanduser(),
        rag_top_k=_env_int("OPSPILOT_RAG_TOP_K", 5),
        rag_embedding_model=os.getenv(
            "OPSPILOT_RAG_EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
        ),
        rag_reranker_model=os.getenv(
            "OPSPILOT_RAG_RERANKER_MODEL", "BAAI/bge-reranker-base"
        ),
        rag_vector_backend=os.getenv("OPSPILOT_RAG_VECTOR_BACKEND", "local").lower(),
        prompt_version=os.getenv("OPSPILOT_PROMPT_VERSION", "2026-09-27"),
        langfuse_enabled=_env_bool("OPSPILOT_LANGFUSE_ENABLED", True),
        langfuse_public_key=os.getenv("LANGFUSE_PUBLIC_KEY") or None,
        langfuse_secret_key=os.getenv("LANGFUSE_SECRET_KEY") or None,
        langfuse_host=os.getenv(
            "LANGFUSE_HOST", "https://cloud.langfuse.com"
        ).strip()
        or "https://cloud.langfuse.com",
    )


def reset_settings_cache() -> None:
    """Clear the cached settings (used by tests that patch env vars)."""
    get_settings.cache_clear()
