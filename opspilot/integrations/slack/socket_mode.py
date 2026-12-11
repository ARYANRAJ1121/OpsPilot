"""
Slack Socket Mode — Slack opens a websocket to this process.

No public URL, no Cloudflare tunnel, no re-pasting Request URLs.
The agent still has to be running (``opspilot serve``).
"""

from __future__ import annotations

from typing import Any

import structlog
from slack_bolt.async_app import AsyncApp

from opspilot.config import get_settings

log = structlog.get_logger(__name__)


async def start_socket_mode(bolt: AsyncApp, *, settings: Any | None = None) -> Any | None:
    """Connect Socket Mode when SLACK_APP_TOKEN is an xapp- token."""
    cfg = settings or get_settings()
    if not cfg.slack_socket_mode:
        return None

    from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler

    handler = AsyncSocketModeHandler(bolt, cfg.slack_app_token)
    await handler.connect_async()  # type: ignore[no-untyped-call]
    log.info("slack.socket_mode_ready")
    return handler


async def stop_socket_mode(handler: Any | None) -> None:
    if handler is None:
        return
    try:
        await handler.close_async()
    except Exception:
        log.debug("slack.socket_mode_close_failed")
