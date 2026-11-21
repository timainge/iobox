"""MCP calendar and file tools."""

from pathlib import Path
from typing import Any

from iobox.mcp_server import _core
from iobox.mcp_server._core import (
    ToolInputError,
    _fan_out_filter,
    _tool,
    _with_slot_errors,
)
from iobox.mcp_server._paths import (
    _confine_existing_file,
    _confine_output_dir,
    _confine_path,
    _write_new_file,
    _write_text,
)
from iobox.providers.base import EventQuery, FileQuery
from iobox.utils import resource_filename


def _calendar(provider: str | None, workspace: str | None, tool: str) -> Any:
    return _core._resolve_slot("calendar", provider, workspace, tool).provider


def _files(provider: str | None, workspace: str | None, tool: str) -> Any:
    return _core._resolve_slot("file", provider, workspace, tool).provider


# ── Calendar ──────────────────────────────────────────────────────────────────


@_tool
def list_events(
    after: str | None = None,
    before: str | None = None,
    text: str | None = None,
    provider: str | None = None,
    max_results: int = 25,
    workspace: str | None = None,
) -> list[dict]:
    """List calendar events across every calendar in the workspace.

    Each result carries ``slot`` (the calendar it came from): pass it as
    ``provider`` to fetch or change that event. Slots that fail are reported
    as trailing ``{"slot", "error"}`` entries.

    Args:
        after: Start date (YYYY-MM-DD).
        before: End date (YYYY-MM-DD, inclusive).
        text: Only events matching this text.
        provider: Calendar slot name (default: all calendars).
        max_results: Maximum results (default 25).
        workspace: Optional workspace name (default: active workspace).
    """
    ws = _core._get_workspace(workspace)
    providers = _fan_out_filter(ws, "calendar", provider)
    query = EventQuery(text=text, after=after, before=before, max_results=max_results)
    events = ws.list_events(query, providers=providers)
    return _with_slot_errors(ws, [dict(e) for e in events])


@_tool
def get_event(event_id: str, provider: str | None = None, workspace: str | None = None) -> dict:
    """Get one calendar event by ID.

    Args:
        event_id: Event ID.
        provider: Calendar slot the event is in; required with several calendars.
        workspace: Optional workspace name (default: active workspace).
    """
    try:
        return dict(_calendar(provider, workspace, "get_event").get_event(event_id))
    except KeyError:
        raise ToolInputError(f"Event '{event_id}' not found.") from None


@_tool
def save_event(
    event_id: str,
    output_dir: str = ".",
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Save a calendar event as a Markdown file.

    Args:
        event_id: Event ID.
        output_dir: Directory inside the MCP root; relative paths resolve under it.
        provider: Calendar slot the event is in.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``filepath`` and ``title``.
    """
    from iobox.processing.markdown import convert_event_to_markdown

    out = _confine_output_dir(output_dir)
    event = _calendar(provider, workspace, "save_event").get_event(event_id)
    filename = resource_filename(event.get("title"), event_id, "event")
    filepath = _write_text(out, filename, convert_event_to_markdown(event))
    return {"filepath": filepath, "title": event.get("title", "")}


@_tool
def create_event(
    title: str,
    start: str,
    end: str,
    description: str | None = None,
    location: str | None = None,
    attendees: list[str] | None = None,
    all_day: bool = False,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Create a calendar event.

    Args:
        title: Event title.
        start: ISO 8601 start (e.g. ``"2026-04-01T09:00:00"``), or ``YYYY-MM-DD``
            for all-day events.
        end: ISO 8601 end, or ``YYYY-MM-DD``.
        description: Optional description.
        location: Optional location.
        attendees: Optional attendee email addresses.
        all_day: Treat start/end as dates (default False).
        provider: Calendar slot to create it in; required with several calendars.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``id`` and ``title``.
    """
    event = _calendar(provider, workspace, "create_event").create_event(
        title=title,
        start=start,
        end=end,
        all_day=all_day,
        description=description,
        location=location,
        attendees=attendees or [],
    )
    return {"id": event.get("id", ""), "title": event.get("title", title)}


@_tool
def update_event(
    event_id: str,
    updates: dict,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Update fields on a calendar event.

    Args:
        event_id: Event ID.
        updates: Fields to change, e.g. ``{"title": "...", "start": "..."}``.
        provider: Calendar slot the event is in.
        workspace: Optional workspace name (default: active workspace).
    """
    return dict(_calendar(provider, workspace, "update_event").update_event(event_id, updates))


@_tool
def delete_event(event_id: str, provider: str | None = None, workspace: str | None = None) -> dict:
    """Delete a calendar event.

    Args:
        event_id: Event ID.
        provider: Calendar slot the event is in.
        workspace: Optional workspace name (default: active workspace).
    """
    _calendar(provider, workspace, "delete_event").delete_event(event_id)
    return {"event_id": event_id, "status": "deleted"}


@_tool
def rsvp_event(
    event_id: str,
    response: str,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Respond to a calendar invitation.

    Args:
        event_id: Event ID.
        response: ``"accepted"``, ``"declined"`` or ``"tentative"``.
        provider: Calendar slot the event is in.
        workspace: Optional workspace name (default: active workspace).
    """
    if response not in ("accepted", "declined", "tentative"):
        raise ToolInputError("response must be accepted, declined or tentative.")
    return dict(_calendar(provider, workspace, "rsvp_event").rsvp(event_id, response))


# ── Files ─────────────────────────────────────────────────────────────────────


@_tool
def list_files(
    query: str,
    provider: str | None = None,
    max_results: int = 20,
    workspace: str | None = None,
) -> list[dict]:
    """Search files across every drive in the workspace.

    Each result carries ``slot`` (the drive it came from): pass it as
    ``provider`` to fetch or change that file. Slots that fail are reported as
    trailing ``{"slot", "error"}`` entries.

    Args:
        query: Search text (required — avoids listing every file).
        provider: File slot name (default: all drives).
        max_results: Maximum results (default 20).
        workspace: Optional workspace name (default: active workspace).
    """
    ws = _core._get_workspace(workspace)
    providers = _fan_out_filter(ws, "file", provider)
    files = ws.list_files(FileQuery(text=query, max_results=max_results), providers=providers)
    return _with_slot_errors(ws, [dict(f) for f in files])


@_tool
def get_file(file_id: str, provider: str | None = None, workspace: str | None = None) -> dict:
    """Get file metadata by ID.

    Args:
        file_id: File ID.
        provider: File slot the file is in; required with several drives.
        workspace: Optional workspace name (default: active workspace).
    """
    try:
        return dict(_files(provider, workspace, "get_file").get_file(file_id))
    except KeyError:
        raise ToolInputError(f"File '{file_id}' not found.") from None


@_tool
def get_file_content(
    file_id: str, provider: str | None = None, workspace: str | None = None
) -> dict:
    """Get the text content of a file.

    Args:
        file_id: File ID.
        provider: File slot the file is in.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``content`` (str).
    """
    return {"content": _files(provider, workspace, "get_file_content").get_file_content(file_id)}


@_tool
def save_file(
    file_id: str,
    output_dir: str = ".",
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Save a file's metadata and extracted text as a Markdown file.

    Args:
        file_id: File ID.
        output_dir: Directory inside the MCP root; relative paths resolve under it.
        provider: File slot the file is in.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``filepath`` and ``name``.
    """
    from iobox.processing.markdown import convert_file_to_markdown

    out = _confine_output_dir(output_dir)
    meta = _files(provider, workspace, "save_file").get_file(file_id)
    filename = resource_filename(meta.get("title") or meta.get("name"), file_id, "file")
    filepath = _write_text(out, filename, convert_file_to_markdown(meta))
    return {"filepath": filepath, "name": meta.get("title") or meta.get("name", "")}


@_tool
def download_file(
    file_id: str,
    output_path: str,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Download a file's bytes to disk.

    Args:
        file_id: File ID.
        output_path: File to write, inside the MCP root. An existing file is
            never overwritten.
        provider: File slot the file is in.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``filepath`` and ``bytes_written``.
    """
    path = _confine_path(output_path, purpose="output_path")
    if path.exists() or path.is_symlink():
        raise ToolInputError(f"Refusing to overwrite existing file {str(path)!r}.")
    data = _files(provider, workspace, "download_file").download_file(file_id)
    _write_new_file(path, data)
    return {"filepath": str(path), "bytes_written": len(data)}


@_tool
def upload_file(
    local_path: str,
    name: str | None = None,
    parent_id: str | None = None,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Upload a local file.

    Args:
        local_path: File inside the MCP root; relative paths resolve under it.
        name: Name in the drive (default: the file's name).
        parent_id: Optional parent folder ID.
        provider: File slot to upload to; required with several drives.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``id`` and ``name``.
    """
    resolved = _confine_existing_file(local_path, purpose="local_path")
    f = _files(provider, workspace, "upload_file").upload_file(
        str(resolved), parent_id=parent_id, name=name or Path(local_path).name
    )
    return {"id": f.get("id", ""), "name": f.get("title") or f.get("name", "")}


@_tool
def delete_file(
    file_id: str,
    permanent: bool = False,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Delete a file (to the trash by default; OneDrive deletes are always permanent).

    Args:
        file_id: File ID.
        permanent: Delete permanently, skipping the trash.
        provider: File slot the file is in.
        workspace: Optional workspace name (default: active workspace).
    """
    _files(provider, workspace, "delete_file").delete_file(file_id, permanent=permanent)
    return {"file_id": file_id, "status": "deleted_permanently" if permanent else "trashed"}


@_tool
def create_folder(
    name: str,
    parent_id: str | None = None,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Create a folder.

    Args:
        name: Folder name.
        parent_id: Optional parent folder ID.
        provider: File slot to create it in.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``id`` and ``name``.
    """
    f = _files(provider, workspace, "create_folder").create_folder(name, parent_id=parent_id)
    return {"id": f.get("id", ""), "name": f.get("title") or f.get("name", name)}
