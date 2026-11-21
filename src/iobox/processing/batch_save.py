"""
Save every email matching a query as Markdown — shared by the CLI and MCP server.

Searches across the workspace's email slots, skips messages already saved in
the output directory (and, with ``sync``, those recorded by a previous run),
then fetches the rest from the slot each one came from.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import TYPE_CHECKING, Any

from iobox.processing.file_manager import (
    SyncState,
    check_for_duplicates,
    download_email_attachments,
    save_email_to_markdown,
)
from iobox.processing.markdown_converter import convert_email_to_markdown, email_data_to_dict

if TYPE_CHECKING:
    from iobox.providers.base import EmailQuery
    from iobox.workspace import Workspace


@dataclass
class BatchSaveResult:
    """Outcome of :func:`save_emails_matching`."""

    matched: int = 0
    saved: list[dict[str, str]] = field(default_factory=list)  # {message_id, subject, slot}
    skipped_ids: list[str] = field(default_factory=list)
    failed: list[dict[str, str]] = field(default_factory=list)  # {message_id, slot, error}
    attachment_count: int = 0
    #: Slots whose search failed (slot name → error).
    slot_errors: dict[str, str] = field(default_factory=dict)
    #: Lower bound used for an incremental sync run, when it narrowed the window.
    incremental_from: date | None = None
    #: The sync state's query differs from this one, so a full sync ran.
    query_changed: bool = False
    #: ``True``/``False`` when ``sync`` was requested: whether the window advanced.
    sync_complete: bool | None = None
    #: At least ``max_results`` matched, so there may be more.
    truncated: bool = False


def save_emails_matching(
    ws: Workspace,
    query: EmailQuery,
    output_dir: str,
    *,
    provider: str | None = None,
    content_type: str = "text/html",
    download_attachments: bool = False,
    attachment_filters: list[str] | None = None,
    include_inline: bool = False,
    sync: bool = False,
) -> BatchSaveResult:
    """Save the messages matching *query* to *output_dir* (see module docstring).

    ``query.text`` identifies the sync stream; with ``sync`` a later run
    re-runs it from the day before the last complete run. The window only
    advances when every match was saved, no slot failed and fewer than
    ``query.max_results`` matched.
    """
    result = BatchSaveResult()
    query_key = query.text or query.raw_query or ""
    sync_state = SyncState(output_dir)
    run_started = datetime.now(timezone.utc)
    if sync and sync_state.load():
        window_after = sync_state.incremental_after(query_key, query.after)
        if window_after != query.after:
            result.incremental_from = window_after
            query.after = window_after
        elif sync_state.query and sync_state.query != query_key:
            result.query_changed = True

    matches = ws.search_emails(query, providers=[provider] if provider else None)
    result.slot_errors = dict(ws.last_errors)
    result.matched = len(matches)
    result.truncated = len(matches) >= query.max_results

    ids = [m["message_id"] for m in matches]
    duplicates = set(check_for_duplicates(ids, output_dir))
    if sync:
        duplicates |= {mid for mid in ids if sync_state.is_synced(mid)}
    result.skipped_ids = [mid for mid in ids if mid in duplicates]

    by_slot: dict[str | None, list[str]] = defaultdict(list)
    for m in matches:
        if m["message_id"] not in duplicates:
            by_slot[m.get("slot")].append(m["message_id"])

    for slot_name, slot_ids in by_slot.items():
        try:
            slot_provider = ws.get_email_provider(slot_name)
            fetched = slot_provider.batch_get_emails(slot_ids, preferred_content_type=content_type)
        except Exception as exc:
            result.failed += [
                {"message_id": mid, "slot": slot_name or "", "error": str(exc)} for mid in slot_ids
            ]
            continue
        for raw in fetched:
            _save_one(
                result,
                raw,
                slot_name or "",
                slot_provider,
                output_dir,
                download_attachments,
                attachment_filters or [],
                include_inline,
            )

    if sync:
        result.sync_complete = not result.failed and not result.truncated and not result.slot_errors
        sync_state.record_run(
            query=query_key,
            started_at=run_started,
            saved_ids=[s["message_id"] for s in result.saved],
            complete=result.sync_complete,
        )
    return result


def _save_one(
    result: BatchSaveResult,
    raw: Any,
    slot_name: str,
    slot_provider: Any,
    output_dir: str,
    download_attachments: bool,
    attachment_filters: list[str],
    include_inline: bool,
) -> None:
    data = email_data_to_dict(raw)
    mid = data.get("message_id", "")
    if "error" in data:
        result.failed.append({"message_id": mid, "slot": slot_name, "error": data["error"]})
        return
    try:
        save_email_to_markdown(data, convert_email_to_markdown(data), output_dir)
        result.saved.append(
            {"message_id": mid, "subject": data.get("subject") or "", "slot": slot_name}
        )
        if download_attachments and data.get("attachments"):
            res = download_email_attachments(
                email_data=data,
                output_dir=output_dir,
                attachment_filters=attachment_filters,
                download_fn=slot_provider.download_attachment,
                include_inline=include_inline,
            )
            result.attachment_count += res["downloaded_count"]
    except Exception as exc:
        result.failed.append({"message_id": mid, "slot": slot_name, "error": str(exc)})
