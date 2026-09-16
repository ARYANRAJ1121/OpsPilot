"""Slack Socket Mode is skipped unless an xapp- token is set."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from opspilot.config import Settings
from opspilot.integrations.slack.socket_mode import start_socket_mode, stop_socket_mode


def _settings(**overrides) -> Settings:
    base = dict(
        groq_api_key=None,
        llm_model="openai/gpt-oss-20b",
        llm_temperature=0.1,
        llm_enabled=False,
        confidence_auto_execute_threshold=0.7,
        trace_dir=Path("trace_store"),
        slack_bot_token="xoxb-test",
        slack_signing_secret="secret",
        slack_app_token=None,
        slack_allowed_channels=(),
        slack_status_poll_seconds=5.0,
        slack_ack_timeout_seconds=3.0,
        slack_max_incidents_per_minute=30,
        guardrails_enabled=True,
        guardrails_llm=False,
        llm_planning=False,
        llm_planning_model="llama-3.3-70b-versatile",
        jira_webhook_secret=None,
        github_webhook_secret=None,
        webhook_require_signatures=False,
        checkpoint_backend="memory",
        checkpoint_path=Path("trace_store/checkpoints.sqlite"),
        approval_queue_path=Path("trace_store/pending_approvals.json"),
        approval_api_token=None,
        remediation_mode="simulated",
        tickets_webhook_secret=None,
        logs_webhook_secret=None,
    )
    base.update(overrides)
    return Settings(**base)


def test_socket_mode_off_without_app_token() -> None:
    assert _settings().slack_socket_mode is False


def test_socket_mode_on_with_xapp_token() -> None:
    s = _settings(slack_app_token="xapp-123")
    assert s.slack_socket_mode is True


@pytest.mark.asyncio
async def test_start_socket_mode_noop_without_token() -> None:
    assert await start_socket_mode(MagicMock(), settings=_settings()) is None


@pytest.mark.asyncio
async def test_start_socket_mode_connects() -> None:
    fake = MagicMock()
    fake.connect_async = AsyncMock()
    with patch(
        "slack_bolt.adapter.socket_mode.async_handler.AsyncSocketModeHandler",
        return_value=fake,
    ):
        handler = await start_socket_mode(
            MagicMock(),
            settings=_settings(slack_app_token="xapp-123"),
        )
    assert handler is fake
    fake.connect_async.assert_awaited_once()
    fake.close_async = AsyncMock()
    await stop_socket_mode(fake)
    fake.close_async.assert_awaited_once()
