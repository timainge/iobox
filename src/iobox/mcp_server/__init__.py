"""
MCP server for iobox.

Exposes workspace tools (email, calendar, files, cross-type search) to Claude
Desktop, Cursor, VS Code and other MCP hosts. Every tool acts on a workspace
(``iobox space``): the active one, or the one named with ``workspace=``.

Install with ``pip install 'iobox[mcp]'``; run with ``iobox-mcp``.
"""

from iobox.mcp_server._calendar_files_tools import (
    create_event,
    create_folder,
    delete_event,
    delete_file,
    download_file,
    get_event,
    get_file,
    get_file_content,
    list_events,
    list_files,
    rsvp_event,
    save_event,
    save_file,
    update_event,
    upload_file,
)
from iobox.mcp_server._core import (
    _ALL_TOOLS,
    BATCH_MAX_RESULTS,
    ToolInputError,
    mcp,
    register_tools,
)
from iobox.mcp_server._email_tools import (
    batch_forward_emails,
    batch_modify_labels,
    batch_trash_emails,
    create_draft,
    create_filter,
    create_label,
    delete_draft,
    delete_filter,
    download_email_attachment,
    forward_email,
    get_email,
    get_emails,
    list_drafts,
    list_filters,
    list_labels,
    modify_labels,
    poll_emails,
    preview_filter,
    save_email,
    save_emails_by_query,
    save_thread,
    search_emails,
    send_draft,
    send_email,
    trash_email,
    untrash_email,
)
from iobox.mcp_server._paths import PathNotAllowedError
from iobox.mcp_server._workspace_tools import (
    auth_status,
    list_provider_slots,
    list_workspaces,
    search_workspace,
    semantic_search_workspace,
    set_active_workspace,
)


def main() -> None:
    """Run the MCP server over stdio with the tools allowed by ``IOBOX_MODE``."""
    from dotenv import find_dotenv, load_dotenv

    from iobox.auth_policy import set_interactive_auth
    from iobox.modes import get_mode_from_env

    load_dotenv(find_dotenv(usecwd=True))
    # Never open a browser from inside the server; accounts without a usable
    # token report "run `iobox space login`" instead.
    set_interactive_auth(False)
    register_tools(get_mode_from_env())
    mcp.run(transport="stdio")


__all__ = [
    "BATCH_MAX_RESULTS",
    "PathNotAllowedError",
    "ToolInputError",
    "_ALL_TOOLS",
    "auth_status",
    "batch_forward_emails",
    "batch_modify_labels",
    "batch_trash_emails",
    "create_draft",
    "create_event",
    "create_filter",
    "create_folder",
    "create_label",
    "delete_draft",
    "delete_event",
    "delete_file",
    "delete_filter",
    "download_email_attachment",
    "download_file",
    "forward_email",
    "get_email",
    "get_emails",
    "get_event",
    "get_file",
    "get_file_content",
    "list_drafts",
    "list_events",
    "list_files",
    "list_filters",
    "list_labels",
    "list_provider_slots",
    "list_workspaces",
    "main",
    "mcp",
    "modify_labels",
    "poll_emails",
    "preview_filter",
    "register_tools",
    "rsvp_event",
    "save_email",
    "save_emails_by_query",
    "save_event",
    "save_file",
    "save_thread",
    "search_emails",
    "search_workspace",
    "semantic_search_workspace",
    "send_draft",
    "send_email",
    "set_active_workspace",
    "trash_email",
    "untrash_email",
    "update_event",
    "upload_file",
]
