"""
Access mode definitions for iobox.

Defines readonly, standard, and dangerous modes that control which Gmail API
scopes are requested and which CLI commands / MCP tools are available.

Also provides scope constants and aggregation helpers for Google Calendar and
Drive, used by GoogleCalendarProvider and GoogleDriveProvider (tasks 005/006).
"""

import os
from enum import Enum


class AccessMode(str, Enum):
    readonly = "readonly"
    standard = "standard"
    dangerous = "dangerous"


SCOPES_BY_MODE: dict[AccessMode, list[str]] = {
    AccessMode.readonly: [
        "https://www.googleapis.com/auth/gmail.readonly",
    ],
    AccessMode.standard: [
        "https://www.googleapis.com/auth/gmail.modify",
        "https://www.googleapis.com/auth/gmail.compose",
    ],
    AccessMode.dangerous: [
        "https://www.googleapis.com/auth/gmail.modify",
        "https://www.googleapis.com/auth/gmail.compose",
    ],
}

# gmail.modify is a superset of gmail.readonly, so a token with modify
# scope is acceptable when running in readonly mode.
SCOPE_IMPLIES: dict[str, set[str]] = {
    "https://www.googleapis.com/auth/gmail.modify": {
        "https://www.googleapis.com/auth/gmail.readonly",
    },
}

# ── Per-service scope constants ────────────────────────────────────────────────

GMAIL_SCOPES_READONLY: list[str] = ["https://www.googleapis.com/auth/gmail.readonly"]
GMAIL_SCOPES_STANDARD: list[str] = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.compose",
]

CALENDAR_SCOPES_READONLY: list[str] = ["https://www.googleapis.com/auth/calendar.readonly"]
CALENDAR_SCOPES_STANDARD: list[str] = ["https://www.googleapis.com/auth/calendar"]

DRIVE_SCOPES_READONLY: list[str] = ["https://www.googleapis.com/auth/drive.readonly"]
DRIVE_SCOPES_STANDARD: list[str] = ["https://www.googleapis.com/auth/drive"]


def get_google_scopes(services: list[str], mode: str) -> list[str]:
    """Build combined Google OAuth scope list for the given services and mode.

    Args:
        services: Subset of ``["email", "calendar", "drive"]``.
        mode: ``"readonly"`` or ``"standard"`` (dangerous treated as standard).

    Returns:
        Deduplicated list of OAuth scope strings suitable for passing to
        ``InstalledAppFlow`` or ``GoogleAuth``.
    """
    scopes: list[str] = []
    if "email" in services:
        if mode == "readonly":
            scopes.extend(GMAIL_SCOPES_READONLY)
        else:
            scopes.extend(GMAIL_SCOPES_STANDARD)
    if "calendar" in services:
        if mode == "readonly":
            scopes.extend(CALENDAR_SCOPES_READONLY)
        else:
            scopes.extend(CALENDAR_SCOPES_STANDARD)
    if "drive" in services:
        if mode == "readonly":
            scopes.extend(DRIVE_SCOPES_READONLY)
        else:
            scopes.extend(DRIVE_SCOPES_STANDARD)
    # Preserve order, remove exact duplicates.
    seen: set[str] = set()
    result: list[str] = []
    for s in scopes:
        if s not in seen:
            seen.add(s)
            result.append(s)
    return result


def tier_for_mode(mode: str | None) -> str:
    """Return the token-file tier name for a mode string.

    Maps ``"readonly"`` → ``"readonly"`` and everything else →
    ``"standard"``.  Dangerous mode reuses standard-tier tokens.
    """
    return "readonly" if mode == "readonly" else "standard"


_tier_for_mode = tier_for_mode

_MODE_RANK: dict[str, int] = {"readonly": 0, "standard": 1, "dangerous": 2}


def mode_allows(granted: str, required: str) -> bool:
    """Whether an account/server granted *granted* may do what *required* needs."""
    return (
        _MODE_RANK[str(getattr(granted, "value", granted))]
        >= _MODE_RANK[str(getattr(required, "value", required))]
    )


def required_mode(name: str, table: "dict[AccessMode, set[str]]") -> "AccessMode | None":
    """Return the lowest mode whose allowlist in *table* contains *name* (None if none)."""
    return next((m for m in AccessMode if name in table[m]), None)


# CLI command names allowed per mode.
#
# Top-level commands are listed by name; subcommands of the ``email``,
# ``events`` and ``files`` groups are gated individually by their qualified
# name ("email send", "email draft create", "events delete", ...), mirroring
# the MCP tool tiers below. ``space`` only manages local config and is always
# allowed. The same tables give each operation's required *slot* mode: an
# account added as ``readonly`` can never run a ``standard`` command.
_READONLY_CLI = {
    "version",
    "search",
    "space",
    "email",
    "email search",
    "email get",
    "email save",
    "email draft",
    "email draft list",
    "events",
    "events list",
    "events get",
    "events save",
    "files",
    "files list",
    "files get",
    "files save",
}
_STANDARD_CLI = _READONLY_CLI | {
    "email label",
    "email untrash",
    "email draft create",
    "email draft delete",
    "events create",
    "events rsvp",
    "files upload",
    "files mkdir",
}
# Outbound mail (including sending a draft) and deletion are dangerous.
_DANGEROUS_CLI = _STANDARD_CLI | {
    "email send",
    "email forward",
    "email trash",
    "email draft send",
    "events delete",
    "files delete",
}

CLI_COMMANDS_BY_MODE: dict[AccessMode, set[str]] = {
    AccessMode.readonly: _READONLY_CLI,
    AccessMode.standard: _STANDARD_CLI,
    AccessMode.dangerous: _DANGEROUS_CLI,
}

# MCP tool function names allowed per mode.
_READONLY_MCP = {
    # Email reads + saves
    "search_emails",
    "get_email",
    "get_emails",
    "save_email",
    "save_thread",
    "save_emails_by_query",
    "download_email_attachment",
    "list_drafts",
    "list_labels",
    # Cross-type search
    "search_workspace",
    "semantic_search_workspace",
    # Calendar reads + saves
    "list_events",
    "get_event",
    "save_event",
    # File reads + saves
    "list_files",
    "get_file",
    "get_file_content",
    "save_file",
    "download_file",
    # Workspace discovery + auth
    "list_workspaces",
    "list_provider_slots",
    "auth_status",
}
_STANDARD_MCP = _READONLY_MCP | {
    # Email writes (drafts can be created/deleted, but sending one is
    # outbound mail and lives in dangerous). Untrash is a recovery action.
    "create_draft",
    "delete_draft",
    "create_label",
    "modify_labels",
    "batch_modify_labels",
    "untrash_email",
    # Calendar writes
    "create_event",
    "update_event",
    "rsvp_event",
    # File writes
    "upload_file",
    "create_folder",
    # Workspace mutation (config write)
    "set_active_workspace",
}
_DANGEROUS_MCP = _STANDARD_MCP | {
    # Outbound mail
    "send_email",
    "send_draft",
    "forward_email",
    "batch_forward_emails",
    # Deletion
    "trash_email",
    "batch_trash_emails",
    "delete_event",
    "delete_file",
}

MCP_TOOLS_BY_MODE: dict[AccessMode, set[str]] = {
    AccessMode.readonly: _READONLY_MCP,
    AccessMode.standard: _STANDARD_MCP,
    AccessMode.dangerous: _DANGEROUS_MCP,
}


def get_mode_from_env() -> AccessMode:
    """Read IOBOX_MODE from the environment, defaulting to 'standard'."""
    raw = os.environ.get("IOBOX_MODE", "standard").lower().strip()
    try:
        return AccessMode(raw)
    except ValueError:
        valid = ", ".join(m.value for m in AccessMode)
        raise ValueError(f"Invalid IOBOX_MODE={raw!r}. Must be one of: {valid}") from None
