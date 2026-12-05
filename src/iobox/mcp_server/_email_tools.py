"""MCP email tools: search, read, save, send, drafts, labels, trash."""

import base64
from pathlib import Path
from typing import Any

from iobox.mcp_server import _core
from iobox.mcp_server._core import (
    ToolInputError,
    _batch_query,
    _batch_result,
    _email_query,
    _fan_out_filter,
    _tool,
    _with_slot_errors,
)
from iobox.mcp_server._paths import (
    _confine_attachments,
    _confine_output_dir,
    _confine_path,
    _write_new_file,
    _write_text,
)
from iobox.processing.file_manager import download_email_attachments, save_email_to_markdown
from iobox.processing.markdown_converter import (
    convert_email_to_markdown,
    convert_thread_to_markdown,
    email_data_to_dict,
)
from iobox.utils import slugify_text
from iobox.workspace import apply_label_actions, run_batch

# ── Helpers ───────────────────────────────────────────────────────────────────

_VALID_BODY_MODES = ("none", "text", "html", "markdown")


def _provider(provider: str | None, workspace: str | None, tool: str) -> Any:
    # Looked up on the module so tests can patch ``_core._resolve_email_provider``.
    return _core._resolve_email_provider(provider, workspace, tool)


def _apply_body_mode(data: dict[str, Any], mode: str, max_body_chars: int | None) -> dict[str, Any]:
    """Apply a body mode (none|text|html|markdown) and truncation to a fetched email."""
    from iobox.processing.markdown_converter import convert_html_to_markdown, convert_html_to_text

    raw_body = data.get("body", "") or ""
    fetched_type = data.get("content_type", "text/plain")

    if mode == "none":
        data.pop("body", None)
        data.pop("content_type", None)
        return data
    if mode == "markdown":
        data["body"] = (
            convert_html_to_markdown(raw_body) if fetched_type == "text/html" else raw_body
        )
        data["content_type"] = "text/markdown"
    elif mode == "text" and fetched_type == "text/html":
        data["body"] = convert_html_to_text(raw_body)
        data["content_type"] = "text/plain"
    else:
        data["body"] = raw_body

    if max_body_chars is not None and len(data["body"]) > max_body_chars:
        omitted = len(data["body"]) - max_body_chars
        data["body"] = data["body"][:max_body_chars] + f"\n...[truncated {omitted} chars]"
        data["truncated"] = True
    return data


def _body_mode(body: str) -> str:
    mode = body.lower()
    if mode not in _VALID_BODY_MODES:
        raise ToolInputError(f"Invalid body mode {body!r}. Use none|text|html|markdown.")
    return mode


def _batch(
    query: str,
    max_results: int,
    days: int,
    start_date: str | None,
    end_date: str | None,
    provider: str | None,
    workspace: str | None,
    *,
    tool: str,
    count_key: str,
    action: Any,
) -> dict[str, Any]:
    """Search every email slot (or *provider*) and apply *action* to each match.

    Each match is acted on through the slot it came from, after checking that
    slot's mode allows *tool*.
    """
    from iobox.modes import MCP_TOOLS_BY_MODE, required_mode

    eq, note = _batch_query(query, max_results, days, start_date, end_date)
    ws = _core._get_workspace(workspace)
    providers = _fan_out_filter(ws, "email", provider)
    matches = ws.search_emails(eq, providers)[: eq.max_results]
    slot_errors = dict(ws.last_errors)
    if not matches:
        result = _batch_result(count_key, 0, [], [], "No emails found matching the query.")
    else:
        needed = required_mode(tool, MCP_TOOLS_BY_MODE)
        succeeded, failed = run_batch(
            ws,
            matches,
            action,
            required_mode=needed.value if needed else "readonly",
            action_name=tool,
        )
        result = _batch_result(count_key, len(matches), succeeded, failed, note)
    if slot_errors:
        result["slot_errors"] = slot_errors
    return result


# ── Search & read ─────────────────────────────────────────────────────────────


@_tool
def search_emails(
    query: str,
    max_results: int = 10,
    days: int = 7,
    start_date: str | None = None,
    end_date: str | None = None,
    include_spam_trash: bool = False,
    provider: str | None = None,
    workspace: str | None = None,
) -> list[dict]:
    """Search email across every email account in the workspace.

    Fans out across the workspace's email slots (Gmail and/or Outlook) in
    parallel; pass ``provider`` to search one slot only.

    Each result carries ``slot`` (the account it came from): pass it as
    ``provider`` to fetch, save or change that item. Slots that fail are
    reported as trailing ``{"slot", "error"}`` entries rather than silently
    omitted.

    Args:
        query: Search text (Gmail search syntax works on Gmail accounts; Outlook
            accepts free text and basic operators).
        max_results: Maximum number of results in total (default 10).
        days: Days back to search (default 7). Ignored when ``start_date`` is set.
        start_date: Start date YYYY-MM-DD (or YYYY/MM/DD).
        end_date: End date YYYY-MM-DD, inclusive.
        include_spam_trash: Include spam and trash (default False).
        provider: Optional email slot name (e.g. ``"personal-gmail"``).
        workspace: Optional workspace name (default: active workspace).
    """
    eq = _email_query(query, max_results, days, start_date, end_date, include_spam_trash)
    ws = _core._get_workspace(workspace)
    providers = _fan_out_filter(ws, "email", provider)
    results = ws.search_emails(eq, providers=providers)
    return _with_slot_errors(ws, [email_data_to_dict(r) for r in results])


@_tool
def get_email(
    message_id: str,
    body: str = "markdown",
    max_body_chars: int | None = None,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Retrieve one email by message ID, with control over body size.

    A raw-HTML email can be tens of thousands of characters; the default
    ``"markdown"`` body is far more compact, and ``max_body_chars`` caps it.

    Args:
        message_id: Message ID (Gmail message ID or Outlook ImmutableId).
        body: ``"none"`` (headers + attachment manifest only), ``"text"``,
            ``"html"`` or ``"markdown"`` (default).
        max_body_chars: Truncate the body to this many characters and set
            ``truncated: true``. ``None`` means no limit.
        provider: Email slot the message is in (a search result's ``slot``);
            required when the workspace has several email accounts.
        workspace: Optional workspace name (default: active workspace).
    """
    mode = _body_mode(body)
    content_type = "text/html" if mode in ("html", "markdown") else "text/plain"
    p = _provider(provider, workspace, "get_email")
    data = email_data_to_dict(p.get_email_content(message_id, content_type))
    return _apply_body_mode(data, mode, max_body_chars)


@_tool
def get_emails(
    message_ids: list[str],
    body: str = "none",
    max_body_chars: int | None = None,
    provider: str | None = None,
    workspace: str | None = None,
) -> list[dict]:
    """Fetch several emails from one account in one call — the fast path for triage.

    Default ``body="none"`` returns headers (subject, from, to, cc, date,
    labels) and the attachment manifest only.

    Args:
        message_ids: Message IDs to fetch (all from the same account).
        body: Body mode for every message — see ``get_email``.
        max_body_chars: Per-message body truncation (see ``get_email``).
        provider: Email slot the messages are in; required when the workspace
            has several email accounts.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        One entry per requested ID, in order. Missing or failed messages appear
        in place as ``{"message_id": ..., "error": ...}``.
    """
    mode = _body_mode(body)
    content_type = "text/html" if mode in ("html", "markdown") else "text/plain"
    p = _provider(provider, workspace, "get_emails")

    # Index whatever the provider returns by ID: providers may reorder, drop
    # missing IDs (Outlook), or return per-item error rows (Gmail).
    by_id: dict[str, dict[str, Any]] = {}
    try:
        for raw in p.batch_get_emails(list(message_ids), preferred_content_type=content_type):
            mid = raw.get("message_id")
            if mid is not None and mid not in by_id:
                by_id[mid] = dict(raw)
    except Exception:
        by_id = {}  # whole-batch failure: fall back to per-message fetches below.

    out: list[dict] = []
    for mid in message_ids:
        raw = by_id.get(mid)
        if raw is not None and "error" in raw:
            out.append({"message_id": mid, "error": raw["error"]})
            continue
        try:
            if raw is None:
                raw = dict(p.get_email_content(mid, content_type))
            out.append(_apply_body_mode(email_data_to_dict(raw), mode, max_body_chars))
        except Exception as exc:
            out.append({"message_id": mid, "error": str(exc)})
    return out


# ── Save ──────────────────────────────────────────────────────────────────────


@_tool
def save_email(
    message_id: str,
    output_dir: str = ".",
    prefer_html: bool = True,
    download_attachments: bool = False,
    attachment_types: str | None = None,
    include_inline: bool = False,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Save an email as a Markdown file, optionally with its attachments.

    Attachments go to ``<output_dir>/attachments/<message_id>/``; the returned
    manifest lists each saved file. For one attachment by ID without the body,
    use ``download_email_attachment``.

    Args:
        message_id: Message ID.
        output_dir: Directory inside the MCP root (``IOBOX_MCP_ROOT``, default
            ``~/iobox``); relative paths resolve under it.
        prefer_html: Use the HTML part if available (default True).
        download_attachments: Also save every attachment (default False).
        attachment_types: Only these extensions, e.g. ``"pdf,docx"``.
        include_inline: Include inline parts such as signature logos (default False).
        provider: Email slot the message is in (a search result's ``slot``).
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``markdown_path`` and an ``attachments`` manifest of
        ``{filename, path, inline, mime_type, size}``.
    """
    out = _confine_output_dir(output_dir)
    p = _provider(provider, workspace, "save_email")
    content_type = "text/html" if prefer_html else "text/plain"
    email_data = email_data_to_dict(p.get_email_content(message_id, content_type))
    filepath = save_email_to_markdown(email_data, convert_email_to_markdown(email_data), out)

    saved: list[dict] = []
    if download_attachments and email_data.get("attachments"):
        filters = (
            [e.strip().lower() for e in attachment_types.split(",")] if attachment_types else []
        )
        result = download_email_attachments(
            download_fn=p.download_attachment,
            email_data=email_data,
            output_dir=out,
            attachment_filters=filters,
            include_inline=include_inline,
        )
        saved = result.get("saved", [])
    return {"markdown_path": filepath, "attachments": saved}


@_tool
def save_thread(
    thread_id: str,
    output_dir: str = ".",
    provider: str | None = None,
    workspace: str | None = None,
) -> str | dict:
    """Save a whole email thread/conversation as one Markdown file.

    Args:
        thread_id: Thread/conversation ID (a search result's ``thread_id``).
        output_dir: Directory inside the MCP root; relative paths resolve under it.
        provider: Email slot the thread is in.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        Absolute path to the saved file, or ``{"error": ...}``.
    """
    out = _confine_output_dir(output_dir)
    p = _provider(provider, workspace, "save_thread")
    messages = [email_data_to_dict(m) for m in p.get_thread(thread_id)]
    subject = messages[0].get("subject", "thread") if messages else "thread"
    filename = f"{slugify_text(subject) or 'thread'}_{thread_id}.md"
    return _write_text(out, filename, convert_thread_to_markdown(messages))


@_tool
def save_emails_by_query(
    query: str,
    output_dir: str = ".",
    max_results: int = 10,
    days: int = 7,
    start_date: str | None = None,
    end_date: str | None = None,
    prefer_html: bool = True,
    download_attachments: bool = False,
    attachment_types: str | None = None,
    include_inline: bool = False,
    include_spam_trash: bool = False,
    sync: bool = False,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Save every email matching a query, across all email accounts, as Markdown.

    Messages already saved in ``output_dir`` are skipped. Pass ``provider`` to
    search one account only.

    Args:
        query: Search text.
        output_dir: Directory inside the MCP root; relative paths resolve under it.
        max_results: Maximum emails to save (default 10).
        days: Days back to search (default 7).
        start_date: Start date YYYY-MM-DD (overrides days).
        end_date: End date YYYY-MM-DD, inclusive.
        prefer_html: Use the HTML part if available (default True).
        download_attachments: Also save every attachment (default False).
        attachment_types: Only these extensions, e.g. ``"pdf,docx"``.
        include_inline: Include inline parts such as signature logos (default False).
        include_spam_trash: Include spam and trash (default False).
        sync: Incremental sync. Later runs re-run the same query from the day
            before the last complete run and skip messages already saved; the
            window only advances when every match was saved, no account failed
            and fewer than ``max_results`` matched.
        provider: Optional email slot name.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``saved_count``, ``skipped_count``, ``attachment_count``, ``failed``
        (``{message_id, slot, error}``) and, when an account failed to search,
        ``slot_errors``.
    """
    from iobox.processing.batch_save import save_emails_matching

    out = _confine_output_dir(output_dir)
    eq = _email_query(query, max_results, days, start_date, end_date, include_spam_trash)
    ws = _core._get_workspace(workspace)
    _fan_out_filter(ws, "email", provider)
    result = save_emails_matching(
        ws,
        eq,
        out,
        provider=provider,
        content_type="text/html" if prefer_html else "text/plain",
        download_attachments=download_attachments,
        attachment_filters=(
            [e.strip().lower() for e in attachment_types.split(",")] if attachment_types else []
        ),
        include_inline=include_inline,
        sync=sync,
    )
    summary: dict[str, Any] = {
        "saved_count": len(result.saved),
        "skipped_count": len(result.skipped_ids),
        "attachment_count": result.attachment_count,
        "failed": result.failed,
    }
    if not result.matched:
        summary["detail"] = "No emails found."
    if result.slot_errors:
        summary["slot_errors"] = result.slot_errors
    return summary


@_tool
def download_email_attachment(
    message_id: str,
    attachment_id: str,
    output_path: str | None = None,
    return_base64: bool = False,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Download one email attachment by ID.

    Get ``attachment_id`` from the ``attachments`` list returned by
    ``get_email``. To grab every attachment on a message, use
    ``save_email(download_attachments=True)``.

    Args:
        message_id: Message ID containing the attachment.
        attachment_id: Attachment ID from the email's ``attachments`` list.
        output_path: File to write, inside the MCP root; required unless
            ``return_base64``. An existing file is never overwritten.
        return_base64: Return the bytes inline as base64 in ``data`` instead.
        provider: Email slot the message is in.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``{"filepath", "bytes_written"}``, or ``{"data", "bytes_written",
        "encoding": "base64"}``, or ``{"error"}``.
    """
    path: Path | None = None
    if not return_base64:
        if not output_path:
            raise ToolInputError("output_path is required when return_base64=False.")
        path = _confine_path(output_path, purpose="output_path")
        if path.exists() or path.is_symlink():
            raise ToolInputError(f"Refusing to overwrite existing file {str(path)!r}.")
    data = _provider(provider, workspace, "download_email_attachment").download_attachment(
        message_id, attachment_id
    )
    if path is None:
        return {
            "data": base64.b64encode(data).decode("ascii"),
            "bytes_written": len(data),
            "encoding": "base64",
        }
    _write_new_file(path, data)
    return {"filepath": str(path), "bytes_written": len(data)}


# ── Send & forward ────────────────────────────────────────────────────────────


@_tool
def send_email(
    to: str,
    subject: str,
    body: str,
    cc: str | None = None,
    bcc: str | None = None,
    html: bool = False,
    attachments: list[str] | None = None,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Send an email from one account.

    Args:
        to: Recipient address(es), comma-separated.
        subject: Subject line.
        body: Body text (plain text, or HTML with ``html=True``).
        cc: CC recipients, comma-separated.
        bcc: BCC recipients, comma-separated.
        html: Send the body as HTML (default False).
        attachments: Files to attach, each inside the MCP root.
        provider: Email slot to send from; required when the workspace has
            several email accounts.
        workspace: Optional workspace name (default: active workspace).
    """
    files = _confine_attachments(attachments)
    return _provider(provider, workspace, "send_email").send_message(
        to=to,
        subject=subject,
        body=body,
        cc=cc,
        bcc=bcc,
        content_type="html" if html else "plain",
        attachments=files,
    )


@_tool
def forward_email(
    message_id: str,
    to: str,
    note: str | None = None,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Forward one email.

    Args:
        message_id: Message to forward.
        to: Recipient address.
        note: Optional text above the forwarded message.
        provider: Email slot the message is in.
        workspace: Optional workspace name (default: active workspace).
    """
    p = _provider(provider, workspace, "forward_email")
    return p.forward_message(message_id=message_id, to=to, comment=note)


@_tool
def batch_forward_emails(
    query: str,
    to: str,
    max_results: int = 10,
    days: int = 7,
    start_date: str | None = None,
    end_date: str | None = None,
    note: str | None = None,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Forward every email matching a query (across accounts, or one with ``provider``).

    Args:
        query: Search text.
        to: Recipient address.
        max_results: Maximum messages to forward (default 10, capped at 100).
        days: Days back to search (default 7; must be >= 1 unless ``start_date`` is set).
        start_date: Start date YYYY-MM-DD (overrides days).
        end_date: End date YYYY-MM-DD, inclusive.
        note: Optional text above each forwarded message.
        provider: Optional email slot name.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``forwarded_count`` (successes), ``matched_count``, ``succeeded`` (IDs)
        and ``failed`` (``{message_id, slot, error}``). One failure doesn't stop
        the rest.
    """
    return _batch(
        query,
        max_results,
        days,
        start_date,
        end_date,
        provider,
        workspace,
        tool="batch_forward_emails",
        count_key="forwarded_count",
        action=lambda p, mid: p.forward_message(message_id=mid, to=to, comment=note),
    )


# ── Drafts ────────────────────────────────────────────────────────────────────


@_tool
def create_draft(
    to: str,
    subject: str,
    body: str,
    cc: str | None = None,
    bcc: str | None = None,
    html: bool = False,
    attachments: list[str] | None = None,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Create an email draft (not sent).

    Args:
        to: Recipient address(es), comma-separated.
        subject: Subject line.
        body: Body text (plain text, or HTML with ``html=True``).
        cc: CC recipients, comma-separated.
        bcc: BCC recipients, comma-separated.
        html: Use an HTML body (default False).
        attachments: Files to attach, each inside the MCP root.
        provider: Email slot to create the draft in.
        workspace: Optional workspace name (default: active workspace).
    """
    files = _confine_attachments(attachments)
    return _provider(provider, workspace, "create_draft").create_draft(
        to=to,
        subject=subject,
        body=body,
        cc=cc,
        bcc=bcc,
        content_type="html" if html else "plain",
        attachments=files,
    )


@_tool
def list_drafts(
    max_results: int = 10,
    provider: str | None = None,
    workspace: str | None = None,
) -> list[dict]:
    """List drafts on one email account.

    Args:
        max_results: Maximum drafts to return (default 10).
        provider: Email slot to list.
        workspace: Optional workspace name (default: active workspace).
    """
    return list(_provider(provider, workspace, "list_drafts").list_drafts(max_results=max_results))


@_tool
def send_draft(draft_id: str, provider: str | None = None, workspace: str | None = None) -> dict:
    """Send an existing draft.

    Args:
        draft_id: Draft ID (from ``list_drafts``).
        provider: Email slot the draft is in.
        workspace: Optional workspace name (default: active workspace).
    """
    return _provider(provider, workspace, "send_draft").send_draft(draft_id)


@_tool
def delete_draft(draft_id: str, provider: str | None = None, workspace: str | None = None) -> dict:
    """Permanently delete a draft.

    Args:
        draft_id: Draft ID (from ``list_drafts``).
        provider: Email slot the draft is in.
        workspace: Optional workspace name (default: active workspace).
    """
    return _provider(provider, workspace, "delete_draft").delete_draft(draft_id)


# ── Labels ────────────────────────────────────────────────────────────────────


@_tool
def list_labels(provider: str | None = None, workspace: str | None = None) -> dict:
    """List the labels (Gmail) or categories (Outlook) on one email account.

    Args:
        provider: Email slot to list.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``labels``: label ID → display name.
    """
    return {"labels": _provider(provider, workspace, "list_labels").list_tags()}


@_tool
def create_label(name: str, provider: str | None = None, workspace: str | None = None) -> dict:
    """Create a label/category, including nested Gmail labels (``"Parent/child"``).

    ``modify_labels(add_label=...)`` already creates a missing label, so use
    this only to create one without tagging a message. An existing label is
    returned rather than an error.

    Args:
        name: Label name (``/``-delimited for nesting on Gmail).
        provider: Email slot to create it on.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``id`` and ``name`` of the created (or existing) label.
    """
    try:
        return _provider(provider, workspace, "create_label").create_tag(name)
    except NotImplementedError:
        raise ToolInputError("This provider does not support label creation.") from None


@_tool
def modify_labels(
    message_id: str,
    mark_read: bool = False,
    mark_unread: bool = False,
    star: bool = False,
    unstar: bool = False,
    archive: bool = False,
    add_label: str | None = None,
    remove_label: str | None = None,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Change labels/flags on one email.

    Args:
        message_id: Message ID.
        mark_read: Mark as read.
        mark_unread: Mark as unread.
        star: Star.
        unstar: Unstar.
        archive: Archive (remove from the inbox).
        add_label: Label/category name to add (created if missing).
        remove_label: Label/category name to remove.
        provider: Email slot the message is in.
        workspace: Optional workspace name (default: active workspace).
    """
    apply_label_actions(
        _provider(provider, workspace, "modify_labels"),
        message_id,
        mark_read=mark_read,
        mark_unread=mark_unread,
        star=star,
        unstar=unstar,
        archive=archive,
        add_label=add_label,
        remove_label=remove_label,
    )
    return {"message_id": message_id, "status": "modified"}


@_tool
def batch_modify_labels(
    query: str,
    max_results: int = 10,
    days: int = 7,
    start_date: str | None = None,
    end_date: str | None = None,
    mark_read: bool = False,
    mark_unread: bool = False,
    star: bool = False,
    unstar: bool = False,
    archive: bool = False,
    add_label: str | None = None,
    remove_label: str | None = None,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Change labels/flags on every email matching a query.

    Args:
        query: Search text.
        max_results: Maximum messages to change (default 10, capped at 100).
        days: Days back to search (default 7; must be >= 1 unless ``start_date`` is set).
        start_date: Start date YYYY-MM-DD (overrides days).
        end_date: End date YYYY-MM-DD, inclusive.
        mark_read: Mark as read.
        mark_unread: Mark as unread.
        star: Star.
        unstar: Unstar.
        archive: Archive (remove from the inbox).
        add_label: Label/category name to add.
        remove_label: Label/category name to remove.
        provider: Optional email slot name.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``modified_count`` (successes), ``matched_count``, ``succeeded`` (IDs)
        and ``failed`` (``{message_id, slot, error}``).
    """
    ops: dict[str, Any] = {
        "mark_read": mark_read,
        "mark_unread": mark_unread,
        "star": star,
        "unstar": unstar,
        "archive": archive,
        "add_label": add_label,
        "remove_label": remove_label,
    }
    if (mark_read and mark_unread) or (star and unstar):
        raise ToolInputError("mark_read/mark_unread and star/unstar cannot be combined.")
    return _batch(
        query,
        max_results,
        days,
        start_date,
        end_date,
        provider,
        workspace,
        tool="batch_modify_labels",
        count_key="modified_count",
        action=lambda p, mid: apply_label_actions(p, mid, **ops),
    )


# ── Trash ─────────────────────────────────────────────────────────────────────


@_tool
def trash_email(message_id: str, provider: str | None = None, workspace: str | None = None) -> dict:
    """Move one email to the trash.

    Args:
        message_id: Message ID.
        provider: Email slot the message is in.
        workspace: Optional workspace name (default: active workspace).
    """
    _provider(provider, workspace, "trash_email").trash(message_id)
    return {"message_id": message_id, "status": "trashed"}


@_tool
def untrash_email(
    message_id: str, provider: str | None = None, workspace: str | None = None
) -> dict:
    """Restore one email from the trash.

    Args:
        message_id: Message ID.
        provider: Email slot the message is in.
        workspace: Optional workspace name (default: active workspace).
    """
    _provider(provider, workspace, "untrash_email").untrash(message_id)
    return {"message_id": message_id, "status": "untrashed"}


@_tool
def batch_trash_emails(
    query: str,
    max_results: int = 10,
    days: int = 7,
    start_date: str | None = None,
    end_date: str | None = None,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Move every email matching a query to the trash.

    Args:
        query: Search text.
        max_results: Maximum messages to trash (default 10, capped at 100).
        days: Days back to search (default 7; must be >= 1 unless ``start_date`` is set).
        start_date: Start date YYYY-MM-DD (overrides days).
        end_date: End date YYYY-MM-DD, inclusive.
        provider: Optional email slot name.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``trashed_count`` (successes), ``matched_count``, ``succeeded`` (IDs)
        and ``failed`` (``{message_id, slot, error}``).
    """
    return _batch(
        query,
        max_results,
        days,
        start_date,
        end_date,
        provider,
        workspace,
        tool="batch_trash_emails",
        count_key="trashed_count",
        action=lambda p, mid: p.trash(mid),
    )


# ── Sync polling ──────────────────────────────────────────────────────────────


@_tool
def poll_emails(
    sync_token: str | None = None,
    label: str | None = None,
    label_added: bool = False,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Report messages that changed on one email account since a sync token.

    Call once without ``sync_token`` to get a starting token; call again with
    the returned ``sync_token`` to get what changed since. Pass ``label`` to
    poll one label (e.g. an ingest label), and ``label_added=True`` to also
    report mail that *gained* the label after it arrived (labelled by hand or
    by a filter run later). Label options are Gmail only.

    Args:
        sync_token: Token from the previous call (Gmail historyId); omit to start.
        label: Only messages that carry this label (by name).
        label_added: Also report existing messages that gained ``label``.
        provider: Email slot to poll.
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``sync_token`` (pass it next time) and ``message_ids``. When the token
        has expired, ``expired: true`` and a fresh ``sync_token``: fall back to
        a search (e.g. ``search_emails`` with ``label:NAME``) to catch up.
    """
    p = _provider(provider, workspace, "poll_emails")
    filtered = bool(label or label_added)
    if filtered and not getattr(type(p), "SUPPORTS_HISTORY_FILTERS", False):
        raise ToolInputError("label / label_added polling is only supported for Gmail.")
    if label_added and not label:
        raise ToolInputError("label_added needs label: say which label to watch.")
    if not sync_token:
        return {"sync_token": p.get_sync_state(), "message_ids": []}
    kwargs: dict[str, Any] = {}
    if filtered:
        kwargs["label"] = label
        kwargs["history_types"] = ["messageAdded", "labelAdded"] if label_added else None
    result = p.get_new_messages_with_token(sync_token, **kwargs)
    if result is None:
        return {"expired": True, "sync_token": p.get_sync_state(), "message_ids": []}
    message_ids, new_token = result
    return {"sync_token": new_token, "message_ids": message_ids}


# ── Filters ───────────────────────────────────────────────────────────────────


def _criteria(
    from_addr: str | None,
    to_addr: str | None,
    subject: str | None,
    query: str | None,
    has_attachment: bool,
) -> Any:
    from iobox.providers.base import FilterCriteria

    criteria = FilterCriteria(
        from_addr=from_addr,
        to_addr=to_addr,
        subject=subject,
        query=query,
        has_attachment=has_attachment,
    )
    if criteria.is_empty():
        raise ToolInputError(
            "Give at least one of from_addr, to_addr, subject, query, has_attachment."
        )
    return criteria


def _filter_call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except NotImplementedError as exc:
        raise ToolInputError(str(exc) or "Filters are not supported for this provider.") from None
    except ValueError as exc:
        raise ToolInputError(str(exc)) from None


@_tool
def preview_filter(
    from_addr: str | None = None,
    to_addr: str | None = None,
    subject: str | None = None,
    query: str | None = None,
    has_attachment: bool = False,
    days: int = 90,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Test a Gmail filter before creating it: what recent mail would it match?

    Runs the filter's search over the last ``days`` days and summarises it by
    sender: count, display names and a few sample subjects/dates. Reads
    headers only, never message bodies. Use it to check a query catches every
    wanted sender and nothing personal.

    Args:
        from_addr: Sender(s), Gmail filter syntax (``a@x.com OR @y.org``).
        to_addr: Recipient(s).
        subject: Subject words.
        query: Any Gmail search query (``list:news.example.com``).
        has_attachment: Only mail with attachments.
        days: How far back to look (default 90).
        provider: Email slot (a Gmail account).
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``query``, ``days``, ``total``, ``truncated`` and ``senders``.
    """
    criteria = _criteria(from_addr, to_addr, subject, query, has_attachment)
    p = _provider(provider, workspace, "preview_filter")
    return _filter_call(p.preview_filter, criteria, days)


@_tool
def list_filters(provider: str | None = None, workspace: str | None = None) -> list[dict]:
    """List the Gmail filters on one account (criteria and actions, label names resolved).

    Args:
        provider: Email slot (a Gmail account).
        workspace: Optional workspace name (default: active workspace).
    """
    return _filter_call(_provider(provider, workspace, "list_filters").list_filters)


@_tool
def create_filter(
    from_addr: str | None = None,
    to_addr: str | None = None,
    subject: str | None = None,
    query: str | None = None,
    has_attachment: bool = False,
    add_label: str | None = None,
    remove_inbox: bool = False,
    mark_read: bool = False,
    never_spam: bool = False,
    apply_to_existing: bool = False,
    days: int = 90,
    provider: str | None = None,
    workspace: str | None = None,
) -> dict:
    """Create a Gmail filter for future mail; optionally label current matches too.

    Run ``preview_filter`` with the same criteria first. Creating a filter
    identical to an existing one returns the existing filter
    (``status: "exists"``). Needs the account's gmail.settings.basic
    permission: older sign-ins get a "re-consent needed" error naming the
    `iobox space login` command to run.

    Args:
        from_addr: Sender(s), Gmail filter syntax (``a@x.com OR @y.org``).
        to_addr: Recipient(s).
        subject: Subject words.
        query: Any Gmail search query.
        has_attachment: Only mail with attachments.
        add_label: Label to apply (created if missing).
        remove_inbox: Skip the inbox (archive).
        mark_read: Mark as read.
        never_spam: Never send to spam.
        apply_to_existing: Also add ``add_label`` to matching mail from the
            last ``days`` days (only the label; other actions aren't applied).
        days: Window for ``apply_to_existing`` (default 90).
        provider: Email slot (a Gmail account).
        workspace: Optional workspace name (default: active workspace).

    Returns:
        ``id``, ``criteria``, ``action``, ``status`` (created|exists), and
        ``applied_count`` when ``apply_to_existing`` ran.
    """
    from iobox.providers.base import FilterAction

    criteria = _criteria(from_addr, to_addr, subject, query, has_attachment)
    action = FilterAction(
        add_label=add_label,
        remove_inbox=remove_inbox,
        mark_read=mark_read,
        never_spam=never_spam,
    )
    p = _provider(provider, workspace, "create_filter")
    return _filter_call(
        p.create_filter, criteria, action, apply_to_existing=apply_to_existing, days=days
    )


@_tool
def delete_filter(
    filter_id: str, provider: str | None = None, workspace: str | None = None
) -> dict:
    """Delete a Gmail filter (IDs from ``list_filters``). Labelled mail keeps its labels.

    Args:
        filter_id: Filter ID.
        provider: Email slot (a Gmail account).
        workspace: Optional workspace name (default: active workspace).
    """
    return _filter_call(_provider(provider, workspace, "delete_filter").delete_filter, filter_id)
