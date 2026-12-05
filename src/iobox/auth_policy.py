"""
Process-wide policy for interactive (browser) OAuth flows.

The CLI may open a browser to authorise an account. Long-running servers such
as the MCP server must not: a consent flow there blocks the tool call, and the
browser hand-off doesn't work from a spawned subprocess. Servers call
``set_interactive_auth(False)`` at start-up; auth code calls
``require_interactive_auth()`` before starting a flow.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class ConsentOptions:
    """How an interactive sign-in reaches the person's browser.

    * default: open a browser on this machine and catch the redirect on a
      random local port.
    * ``no_browser``: print the sign-in URL; the person opens it on any machine
      and pastes back the URL their browser was redirected to (Google) or
      enters a device code (Microsoft).
    * ``port``: catch the redirect on this fixed local port, so it can be
      forwarded from another machine (``ssh -L PORT:localhost:PORT host``).
    """

    no_browser: bool = False
    port: int | None = None


_interactive_allowed = True
_consent_options = ConsentOptions()


class InteractiveAuthRequired(RuntimeError):
    """Raised when an account needs a browser sign-in but interactive auth is disabled."""


def set_interactive_auth(allowed: bool, options: ConsentOptions | None = None) -> None:
    """Allow or forbid interactive OAuth flows for this process (and say how to run them)."""
    global _interactive_allowed, _consent_options
    _interactive_allowed = allowed
    _consent_options = options or ConsentOptions()


def consent_options() -> ConsentOptions:
    """The options interactive sign-ins in this process should use."""
    return _consent_options


def in_remote_session() -> bool:
    """Whether this process runs in an SSH session (a local browser won't reach the person)."""
    return bool(os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"))


def interactive_auth_allowed() -> bool:
    """Whether this process may start an interactive OAuth flow."""
    return _interactive_allowed


def require_interactive_auth(account: str) -> None:
    """Raise :class:`InteractiveAuthRequired` if interactive auth is disabled."""
    if not _interactive_allowed:
        raise InteractiveAuthRequired(
            f"Account {account!r} is not signed in, or its saved sign-in no longer works. "
            "Run `iobox space login` in a terminal, then retry."
        )
