"""CLI serve command is registered (does not start the HTTP server)."""

from __future__ import annotations

import pytest

from opspilot.cli import main


def test_serve_help() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["serve", "--help"])
    assert exc.value.code == 0
