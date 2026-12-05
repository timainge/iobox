"""``iobox email`` — search, read, save, send and organise email across a workspace."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

import typer

from iobox.cli._common import (
    HelpFirstGroup,
    after_option,
    before_option,
    check_slot_name,
    confirm,
    days_option,
    fail,
    format_datetime,
    gate,
    get_workspace,
    max_option,
    output_option,
    pick_slot,
    provider_option,
    warn_slot_errors,
    write_markdown,
    yes_option,
)
from iobox.modes import CLI_COMMANDS_BY_MODE, required_mode
from iobox.processing.file_manager import (
    create_output_directory,
    download_email_attachments,
    save_email_to_markdown,
)
from iobox.processing.markdown_converter import (
    convert_email_to_markdown,
    convert_thread_to_markdown,
    email_data_to_dict,
)
from iobox.providers.base import EmailQuery
from iobox.utils import parse_date_range, slugify_text
from iobox.workspace import Workspace, apply_label_actions, run_batch

app = typer.Typer(
    help="Email: search, read, save, send and organise messages.",
    cls=HelpFirstGroup,
    no_args_is_help=True,
)
draft_app = typer.Typer(help="Email drafts.", cls=HelpFirstGroup, no_args_is_help=True)
app.add_typer(draft_app, name="draft")
filters_app = typer.Typer(
    help="Gmail filters: preview, list, create, delete.", cls=HelpFirstGroup, no_args_is_help=True
)
app.add_typer(filters_app, name="filters")


@app.callback()
def _email_callback(ctx: typer.Context) -> None:
    """Email: search, read, save, send and organise messages."""
    gate(ctx, "email")


@draft_app.callback()
def _draft_callback(ctx: typer.Context) -> None:
    """Email drafts."""
    gate(ctx, "email draft")


@filters_app.callback()
def _filters_callback(ctx: typer.Context) -> None:
    """Gmail filters: preview, list, create, delete."""
    gate(ctx, "email filters")


# ── Helpers ───────────────────────────────────────────────────────────────────


def _query(
    text: str,
    max_results: int,
    days: int | None,
    after: str | None,
    before: str | None,
    include_spam_trash: bool = False,
) -> EmailQuery:
    try:
        start, end = parse_date_range(days, after, before)
    except ValueError as exc:
        fail(str(exc))
    return EmailQuery(
        text=text,
        max_results=max_results,
        after=start,
        before=end,
        include_spam_trash=include_spam_trash,
    )


def _one_target(message_id: str | None, query: str | None, what: str = "MESSAGE_ID") -> None:
    if (message_id is None) == (query is None):
        fail(f"Give either {what} or --query (-q), not both.")


def _required(command: str) -> str:
    mode = required_mode(command, CLI_COMMANDS_BY_MODE)
    return mode.value if mode else "readonly"


def _search_for_batch(
    ws: Workspace, eq: EmailQuery, provider: str | None, *, trash: bool = False
) -> list[dict[str, Any]]:
    providers = check_slot_name(ws, "email", provider)
    typer.echo(f"Searching for emails matching: {eq.text}")
    results = ws.search_trash(eq, providers) if trash else ws.search_emails(eq, providers)
    warn_slot_errors(ws)
    return [dict(r) for r in results]


def _run_batch(
    ws: Workspace,
    messages: list[dict[str, Any]],
    action: Any,
    command: str,
    done_verb: str,
) -> None:
    succeeded, failed = run_batch(
        ws,
        messages,
        action,
        required_mode=_required(command),
        action_name=f"`iobox {command}`",
    )
    for item in failed:
        typer.echo(f"  Failed {item['message_id']} ({item['slot']}): {item['error']}", err=True)
    typer.echo(f"{done_verb} {len(succeeded)} email(s).")
    if failed:
        typer.echo(f"{len(failed)} email(s) failed.", err=True)
        raise typer.Exit(code=1)


def _compose(
    body: str | None, body_file: str | None, html_body: bool, attach: list[str] | None
) -> tuple[str, str, list[str] | None]:
    """Validate send/draft input; return ``(body, content_type, attachments)``."""
    if (body is None) == (body_file is None):
        fail("Give exactly one of --body (-b) or --body-file (-f).")
    content_type = "html" if html_body else "plain"
    if body_file is not None:
        path = Path(body_file)
        if not path.is_file():
            fail(f"File not found: {body_file}")
        body = path.read_text(encoding="utf-8")
        if path.suffix.lower() in (".html", ".htm"):
            content_type = "html"
    for attach_path in attach or []:
        if not Path(attach_path).is_file():
            fail(f"Attachment file not found: {attach_path}")
    assert body is not None
    return body, content_type, attach or None


def _attachment_filters(types: str | None) -> list[str]:
    return [ext.strip().lower() for ext in types.split(",")] if types else []


# ── Search & read ─────────────────────────────────────────────────────────────


@app.command("search")
def email_search(
    ctx: typer.Context,
    query: str = typer.Argument(..., help="Search text (Gmail search syntax on Gmail accounts)"),
    max_results: int = max_option(10),
    days: int = days_option(7),
    after: str | None = after_option(),
    before: str | None = before_option(),
    include_spam_trash: bool = typer.Option(
        False, "--include-spam-trash", help="Include spam and trash"
    ),
    provider: str | None = provider_option(),
    verbose: bool = typer.Option(False, "--verbose", help="Show thread ID and labels"),
) -> None:
    """Search email across every account in the workspace (or one with --provider)."""
    ws = get_workspace(ctx)
    providers = check_slot_name(ws, "email", provider)
    eq = _query(query, max_results, days, after, before, include_spam_trash)
    results = ws.search_emails(eq, providers=providers)
    warn_slot_errors(ws)

    if not results:
        typer.echo("No emails found matching the query.")
        return
    typer.echo(f"Found {len(results)} email(s):\n")
    for i, raw in enumerate(results, 1):
        email = email_data_to_dict(raw)
        typer.echo(f"{i}. {email.get('subject') or '(no subject)'}")
        typer.echo(f"   ID:   {email.get('message_id', '')}  [{email.get('slot', '')}]")
        typer.echo(f"   From: {email.get('from', '')}")
        typer.echo(f"   Date: {format_datetime(email.get('date')) or email.get('date', '')}")
        snippet = html.unescape(email.get("snippet") or "")
        if snippet:
            typer.echo(f"   {snippet[:100]}{'…' if len(snippet) > 100 else ''}")
        if verbose:
            typer.echo(f"   Thread: {email.get('thread_id') or '-'}")
            typer.echo(f"   Labels: {', '.join(email.get('labels') or []) or '-'}")
        typer.echo("")


@app.command("get")
def email_get(
    ctx: typer.Context,
    message_id: str = typer.Argument(..., help="Message ID (from `iobox email search`)"),
    provider: str | None = provider_option(),
) -> None:
    """Print one email as Markdown."""
    ws = get_workspace(ctx)
    slot = pick_slot(ws, "email", provider, "email get")
    try:
        data = email_data_to_dict(slot.provider.get_email_content(message_id, "text/html"))
    except Exception as exc:
        fail(str(exc))
    typer.echo(convert_email_to_markdown(data))


# ── Save ──────────────────────────────────────────────────────────────────────


@app.command("save")
def email_save(
    ctx: typer.Context,
    message_id: str | None = typer.Argument(None, help="Message ID to save"),
    thread: str | None = typer.Option(None, "--thread", help="Save this thread as one file"),
    query: str | None = typer.Option(None, "--query", "-q", help="Save every match (batch)"),
    max_results: int = max_option(10),
    days: int = days_option(7),
    after: str | None = after_option(),
    before: str | None = before_option(),
    output: str = output_option(),
    plain: bool = typer.Option(False, "--plain", help="Prefer the plain-text part over HTML"),
    attachments: bool = typer.Option(False, "--attachments", help="Also download attachments"),
    attachment_types: str | None = typer.Option(
        None, "--attachment-types", help="Only these extensions, e.g. 'pdf,docx'"
    ),
    include_spam_trash: bool = typer.Option(
        False, "--include-spam-trash", help="Include spam and trash (batch mode)"
    ),
    sync: bool = typer.Option(
        False, "--sync", help="Batch mode: only fetch messages new since the last complete run"
    ),
    provider: str | None = provider_option(),
) -> None:
    """Save email as Markdown: one message, a whole --thread, or every --query match."""
    if sum(x is not None for x in (message_id, thread, query)) != 1:
        fail("Give exactly one of MESSAGE_ID, --thread or --query (-q).")
    ws = get_workspace(ctx)
    out_dir = create_output_directory(output)
    content_type = "text/plain" if plain else "text/html"
    filters = _attachment_filters(attachment_types)

    if thread is not None:
        slot = pick_slot(ws, "email", provider, "email save")
        try:
            messages = [email_data_to_dict(m) for m in slot.provider.get_thread(thread)]
        except Exception as exc:
            fail(f"Could not fetch thread {thread}: {exc}")
        subject = messages[0].get("subject", "thread") if messages else "thread"
        path = write_markdown(
            out_dir,
            f"{slugify_text(subject) or 'thread'}_{thread}.md",
            convert_thread_to_markdown(messages),
        )
        typer.echo(f"Saved thread to {path}")
        return

    if message_id is not None:
        slot = pick_slot(ws, "email", provider, "email save")
        try:
            data = email_data_to_dict(slot.provider.get_email_content(message_id, content_type))
        except Exception as exc:
            fail(f"Could not fetch {message_id}: {exc}")
        saved_path = save_email_to_markdown(data, convert_email_to_markdown(data), out_dir)
        typer.echo(f"Saved email to {saved_path}")
        if attachments and data.get("attachments"):
            res = download_email_attachments(
                email_data=data,
                output_dir=out_dir,
                attachment_filters=filters,
                download_fn=slot.provider.download_attachment,
            )
            typer.echo(f"  Downloaded {res['downloaded_count']} attachment(s)")
            for err in res["errors"]:
                typer.echo(f"  Warning: {err}", err=True)
        return

    assert query is not None
    _save_batch(
        ws,
        eq=_query(query, max_results, days, after, before, include_spam_trash),
        out_dir=out_dir,
        content_type=content_type,
        attachments=attachments,
        filters=filters,
        sync=sync,
        provider=provider,
    )


def _save_batch(
    ws: Workspace,
    *,
    eq: EmailQuery,
    out_dir: str,
    content_type: str,
    attachments: bool,
    filters: list[str],
    sync: bool,
    provider: str | None,
) -> None:
    from iobox.processing.batch_save import save_emails_matching

    check_slot_name(ws, "email", provider)
    typer.echo(f"Searching for emails matching: {eq.text}")
    result = save_emails_matching(
        ws,
        eq,
        out_dir,
        provider=provider,
        content_type=content_type,
        download_attachments=attachments,
        attachment_filters=filters,
        sync=sync,
    )
    if result.incremental_from:
        typer.echo(f"Incremental sync: searched from {result.incremental_from} onwards.")
    if result.query_changed:
        typer.echo("Query changed since the last sync; ran a full sync.")
    warn_slot_errors(ws)
    if not result.matched:
        typer.echo("No emails found matching the query.")
    for mid in result.skipped_ids:
        typer.echo(f"Skipping already saved email: {mid}")
    for item in result.saved:
        typer.echo(f"  Saved: {item['subject'] or '(no subject)'}  [{item['slot']}]")
    for item in result.failed:
        typer.echo(f"  Failed {item['message_id']} ({item['slot']}): {item['error']}", err=True)

    if result.sync_complete is True:
        typer.echo("Sync state updated.")
    elif result.sync_complete is False:
        if result.truncated:
            typer.echo(
                f"Sync window not advanced: {eq.max_results} or more matches — "
                "run again (or raise --max) to fetch the rest."
            )
        else:
            typer.echo(
                "Sync window not advanced: some emails or accounts failed; they will be retried."
            )

    if result.matched:
        typer.echo(
            f"\nSaved {len(result.saved)} email(s), skipped {len(result.skipped_ids)} already saved"
            + (f", downloaded {result.attachment_count} attachment(s)" if attachments else "")
            + "."
        )
    if result.failed:
        raise typer.Exit(code=1)


# ── Send & forward ────────────────────────────────────────────────────────────


@app.command("send")
def email_send(
    ctx: typer.Context,
    to: str = typer.Option(..., "--to", "-t", help="Recipient address(es), comma-separated"),
    subject: str = typer.Option(..., "--subject", "-s", help="Subject line"),
    body: str | None = typer.Option(None, "--body", "-b", help="Body text"),
    body_file: str | None = typer.Option(
        None, "--body-file", "-f", help="Read the body from a file"
    ),
    cc: str | None = typer.Option(None, "--cc", help="CC recipients, comma-separated"),
    bcc: str | None = typer.Option(None, "--bcc", help="BCC recipients, comma-separated"),
    html_body: bool = typer.Option(False, "--html", help="Send the body as HTML"),
    attach: list[str] | None = typer.Option(None, "--attach", help="File to attach (repeatable)"),
    provider: str | None = provider_option(),
) -> None:
    """Compose and send an email."""
    text, content_type, files = _compose(body, body_file, html_body, attach)
    ws = get_workspace(ctx)
    slot = pick_slot(ws, "email", provider, "email send")
    try:
        result = slot.provider.send_message(
            to=to,
            subject=subject,
            body=text,
            cc=cc,
            bcc=bcc,
            content_type=content_type,
            attachments=files,
        )
    except Exception as exc:
        fail(f"Could not send: {exc}")
    typer.echo(f"Sent from {slot.name}. Message ID: {result.get('message_id', 'unknown')}")


@app.command("forward")
def email_forward(
    ctx: typer.Context,
    message_id: str | None = typer.Argument(None, help="Message ID to forward"),
    to: str = typer.Option(..., "--to", "-t", help="Recipient address"),
    query: str | None = typer.Option(None, "--query", "-q", help="Forward every match (batch)"),
    max_results: int = max_option(10),
    days: int = days_option(7),
    after: str | None = after_option(),
    before: str | None = before_option(),
    note: str | None = typer.Option(None, "--note", help="Text to put above the forwarded email"),
    yes: bool = yes_option(),
    provider: str | None = provider_option(),
) -> None:
    """Forward one email, or every match of --query (asks first unless --yes)."""
    _one_target(message_id, query)
    ws = get_workspace(ctx)
    if message_id is not None:
        slot = pick_slot(ws, "email", provider, "email forward")
        try:
            result = slot.provider.forward_message(message_id=message_id, to=to, comment=note)
        except Exception as exc:
            fail(f"Could not forward: {exc}")
        typer.echo(f"Forwarded. New message ID: {result.get('message_id', 'unknown')}")
        return

    assert query is not None
    results = _search_for_batch(ws, _query(query, max_results, days, after, before), provider)
    if not results:
        typer.echo("No emails found matching the query.")
        return
    confirm(f"Forward {len(results)} email(s) to {to}?", yes)
    _run_batch(
        ws,
        results,
        lambda p, mid: p.forward_message(message_id=mid, to=to, comment=note),
        "email forward",
        "Forwarded",
    )


# ── Labels & trash ────────────────────────────────────────────────────────────


@app.command("label")
def email_label(
    ctx: typer.Context,
    message_id: str | None = typer.Argument(None, help="Message ID to change"),
    query: str | None = typer.Option(None, "--query", "-q", help="Change every match (batch)"),
    max_results: int = max_option(10),
    days: int = days_option(7),
    after: str | None = after_option(),
    before: str | None = before_option(),
    mark_read: bool = typer.Option(False, "--mark-read", help="Mark as read"),
    mark_unread: bool = typer.Option(False, "--mark-unread", help="Mark as unread"),
    star: bool = typer.Option(False, "--star", help="Star"),
    unstar: bool = typer.Option(False, "--unstar", help="Unstar"),
    archive: bool = typer.Option(False, "--archive", help="Archive (remove from the inbox)"),
    add: str | None = typer.Option(None, "--add", help="Add a label/category by name"),
    remove: str | None = typer.Option(None, "--remove", help="Remove a label/category by name"),
    yes: bool = yes_option(),
    provider: str | None = provider_option(),
) -> None:
    """Change labels/flags on one email, or every match of --query."""
    _one_target(message_id, query)
    if not any((mark_read, mark_unread, star, unstar, archive, add, remove)):
        fail(
            "Specify at least one change: --mark-read, --mark-unread, --star, --unstar, "
            "--archive, --add, --remove"
        )
    ops: dict[str, Any] = {
        "mark_read": mark_read,
        "mark_unread": mark_unread,
        "star": star,
        "unstar": unstar,
        "archive": archive,
        "add_label": add,
        "remove_label": remove,
    }
    if mark_read and mark_unread:
        fail("--mark-read and --mark-unread cannot be used together.")
    if star and unstar:
        fail("--star and --unstar cannot be used together.")

    ws = get_workspace(ctx)
    if message_id is not None:
        slot = pick_slot(ws, "email", provider, "email label")
        try:
            apply_label_actions(slot.provider, message_id, **ops)
        except Exception as exc:
            fail(str(exc))
        typer.echo(f"Updated {message_id}.")
        return

    assert query is not None
    results = _search_for_batch(ws, _query(query, max_results, days, after, before), provider)
    if not results:
        typer.echo("No emails found matching the query.")
        return
    confirm(f"Change labels on {len(results)} email(s)?", yes)
    _run_batch(
        ws,
        results,
        lambda p, mid: apply_label_actions(p, mid, **ops),
        "email label",
        "Updated",
    )


def _trash_command(
    ctx: typer.Context,
    *,
    restore: bool,
    message_id: str | None,
    query: str | None,
    max_results: int,
    days: int,
    after: str | None,
    before: str | None,
    yes: bool,
    provider: str | None,
) -> None:
    command = "email untrash" if restore else "email trash"
    verb, done = ("restore", "Restored") if restore else ("trash", "Trashed")
    _one_target(message_id, query)
    ws = get_workspace(ctx)
    if message_id is not None:
        slot = pick_slot(ws, "email", provider, command)
        try:
            (slot.provider.untrash if restore else slot.provider.trash)(message_id)
        except Exception as exc:
            fail(str(exc))
        typer.echo(f"{done} {message_id}.")
        return

    assert query is not None
    eq = _query(query, max_results, days, after, before)
    results = _search_for_batch(ws, eq, provider, trash=restore)
    if not results:
        typer.echo("No emails found matching the query.")
        return
    confirm(f"{verb.capitalize()} {len(results)} email(s)?", yes)
    _run_batch(
        ws,
        results,
        lambda p, mid: (p.untrash if restore else p.trash)(mid),
        command,
        done,
    )


@app.command("trash")
def email_trash(
    ctx: typer.Context,
    message_id: str | None = typer.Argument(None, help="Message ID to trash"),
    query: str | None = typer.Option(None, "--query", "-q", help="Trash every match (batch)"),
    max_results: int = max_option(10),
    days: int = days_option(7),
    after: str | None = after_option(),
    before: str | None = before_option(),
    yes: bool = yes_option(),
    provider: str | None = provider_option(),
) -> None:
    """Move one email, or every match of --query, to the trash."""
    _trash_command(
        ctx,
        restore=False,
        message_id=message_id,
        query=query,
        max_results=max_results,
        days=days,
        after=after,
        before=before,
        yes=yes,
        provider=provider,
    )


@app.command("untrash")
def email_untrash(
    ctx: typer.Context,
    message_id: str | None = typer.Argument(None, help="Message ID to restore"),
    query: str | None = typer.Option(
        None, "--query", "-q", help="Restore every match in the trash (batch)"
    ),
    max_results: int = max_option(10),
    days: int = days_option(7),
    after: str | None = after_option(),
    before: str | None = before_option(),
    yes: bool = yes_option(),
    provider: str | None = provider_option(),
) -> None:
    """Restore one email, or every match of --query, from the trash."""
    _trash_command(
        ctx,
        restore=True,
        message_id=message_id,
        query=query,
        max_results=max_results,
        days=days,
        after=after,
        before=before,
        yes=yes,
        provider=provider,
    )


# ── Drafts ────────────────────────────────────────────────────────────────────


@draft_app.command("list")
def draft_list(
    ctx: typer.Context,
    max_results: int = max_option(10),
    provider: str | None = provider_option(),
) -> None:
    """List drafts on one account."""
    ws = get_workspace(ctx)
    slot = pick_slot(ws, "email", provider, "email draft list")
    try:
        drafts = slot.provider.list_drafts(max_results=max_results)
    except Exception as exc:
        fail(str(exc))
    if not drafts:
        typer.echo("No drafts found.")
        return
    typer.echo(f"Found {len(drafts)} draft(s) on {slot.name}:")
    for draft in drafts:
        typer.echo(f"\nID: {draft['message_id']}")
        typer.echo(f"  Subject: {draft.get('subject') or '(no subject)'}")
        if draft.get("snippet"):
            typer.echo(f"  Preview: {draft['snippet'][:70]}")


@draft_app.command("create")
def draft_create(
    ctx: typer.Context,
    to: str = typer.Option(..., "--to", "-t", help="Recipient address(es), comma-separated"),
    subject: str = typer.Option(..., "--subject", "-s", help="Subject line"),
    body: str | None = typer.Option(None, "--body", "-b", help="Body text"),
    body_file: str | None = typer.Option(
        None, "--body-file", "-f", help="Read the body from a file"
    ),
    cc: str | None = typer.Option(None, "--cc", help="CC recipients, comma-separated"),
    bcc: str | None = typer.Option(None, "--bcc", help="BCC recipients, comma-separated"),
    html_body: bool = typer.Option(False, "--html", help="Use an HTML body"),
    attach: list[str] | None = typer.Option(None, "--attach", help="File to attach (repeatable)"),
    provider: str | None = provider_option(),
) -> None:
    """Create a draft without sending it."""
    text, content_type, files = _compose(body, body_file, html_body, attach)
    ws = get_workspace(ctx)
    slot = pick_slot(ws, "email", provider, "email draft create")
    try:
        result = slot.provider.create_draft(
            to=to,
            subject=subject,
            body=text,
            cc=cc,
            bcc=bcc,
            content_type=content_type,
            attachments=files,
        )
    except Exception as exc:
        fail(f"Could not create draft: {exc}")
    typer.echo(f"Draft created on {slot.name}. Draft ID: {result.get('message_id', 'unknown')}")


@draft_app.command("send")
def draft_send(
    ctx: typer.Context,
    draft_id: str = typer.Argument(..., help="Draft ID (from `iobox email draft list`)"),
    provider: str | None = provider_option(),
) -> None:
    """Send an existing draft."""
    ws = get_workspace(ctx)
    slot = pick_slot(ws, "email", provider, "email draft send")
    try:
        result = slot.provider.send_draft(draft_id)
    except Exception as exc:
        fail(f"Could not send draft: {exc}")
    typer.echo(f"Draft sent. Message ID: {result.get('message_id', 'unknown')}")


@draft_app.command("delete")
def draft_delete(
    ctx: typer.Context,
    draft_id: str = typer.Argument(..., help="Draft ID (from `iobox email draft list`)"),
    provider: str | None = provider_option(),
) -> None:
    """Permanently delete a draft."""
    ws = get_workspace(ctx)
    slot = pick_slot(ws, "email", provider, "email draft delete")
    try:
        slot.provider.delete_draft(draft_id)
    except Exception as exc:
        fail(f"Could not delete draft: {exc}")
    typer.echo(f"Deleted draft {draft_id}.")


# ── Sync polling ──────────────────────────────────────────────────────────────


@app.command("poll")
def email_poll(
    ctx: typer.Context,
    since: str | None = typer.Option(
        None, "--since", help="Sync token from the previous poll; omit to print a starting token"
    ),
    label: str | None = typer.Option(None, "--label", help="Only messages with this label"),
    label_added: bool = typer.Option(
        False, "--label-added", help="Also report existing mail that gained --label (Gmail)"
    ),
    provider: str | None = provider_option(),
) -> None:
    """Show messages that changed on one account since a sync token."""
    ws = get_workspace(ctx)
    slot = pick_slot(ws, "email", provider, "email poll")
    p = slot.provider
    if label_added and not label:
        fail("--label-added needs --label.")
    filtered = bool(label or label_added)
    if filtered and not getattr(type(p), "SUPPORTS_HISTORY_FILTERS", False):
        fail("--label / --label-added are only supported for Gmail accounts.")
    try:
        if not since:
            typer.echo(f"Sync token: {p.get_sync_state()}")
            return
        kwargs: dict[str, Any] = {}
        if filtered:
            kwargs["label"] = label
            kwargs["history_types"] = ["messageAdded", "labelAdded"] if label_added else None
        result = p.get_new_messages_with_token(since, **kwargs)
        if result is None:
            typer.echo("The sync token has expired; search instead to catch up.", err=True)
            typer.echo(f"Sync token: {p.get_sync_state()}")
            raise typer.Exit(code=2)
    except (ValueError, KeyError) as exc:
        fail(str(exc))
    message_ids, token = result
    typer.echo(f"{len(message_ids)} message(s) changed on {slot.name}:")
    for mid in message_ids:
        typer.echo(f"  {mid}")
    typer.echo(f"Sync token: {token}")


# ── Filters ───────────────────────────────────────────────────────────────────


def _filter_criteria(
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
        fail("Give at least one of --from, --to, --subject, --query, --has-attachment.")
    return criteria


def _filter_call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except NotImplementedError as exc:
        fail(str(exc) or "Filters are not supported for this account.")
    except (ValueError, KeyError, PermissionError) as exc:
        fail(str(exc).strip("'\""))


def _from_opt() -> Any:
    return typer.Option(None, "--from", help="Sender(s): 'a@x.com OR @y.org'")


def _to_opt() -> Any:
    return typer.Option(None, "--to", help="Recipient(s)")


def _subject_opt() -> Any:
    return typer.Option(None, "--subject", help="Subject words")


def _fquery_opt() -> Any:
    return typer.Option(None, "--query", "-q", help="Gmail search query")


def _attach_opt() -> Any:
    return typer.Option(False, "--has-attachment", help="Only mail with attachments")


def _print_filter(f: dict[str, Any]) -> None:
    typer.echo(f"ID: {f.get('id', '')}")
    crit = ", ".join(
        f"{k}={v}" for k, v in (f.get("criteria") or {}).items() if v not in (False, None, "")
    )
    typer.echo(f"  Matches: {crit or '-'}")
    action = f.get("action") or {}
    parts = [f"label {name}" for name in action.get("add_labels", [])]
    parts += [
        text
        for key, text in (
            ("remove_inbox", "skip inbox"),
            ("mark_read", "mark read"),
            ("never_spam", "never spam"),
        )
        if action.get(key)
    ]
    parts += [f"remove label {name}" for name in action.get("remove_labels", [])]
    if action.get("forward"):
        parts.append(f"forward to {action['forward']}")
    typer.echo(f"  Does:    {', '.join(parts) or '-'}")


@filters_app.command("preview")
def filters_preview(
    ctx: typer.Context,
    from_addr: str | None = _from_opt(),
    to_addr: str | None = _to_opt(),
    subject: str | None = _subject_opt(),
    query: str | None = _fquery_opt(),
    has_attachment: bool = _attach_opt(),
    days: int = typer.Option(90, "--days", "-d", help="How far back to look"),
    provider: str | None = provider_option(),
) -> None:
    """Show which recent mail a filter would match, by sender (headers only)."""
    criteria = _filter_criteria(from_addr, to_addr, subject, query, has_attachment)
    slot = pick_slot(get_workspace(ctx), "email", provider, "email filters preview")
    result = _filter_call(slot.provider.preview_filter, criteria, days)
    more = "+" if result["truncated"] else ""
    typer.echo(f"Query: {result['query']}")
    typer.echo(
        f"{result['total']}{more} message(s) in the last {result['days']} days "
        f"from {len(result['senders'])} sender(s) on {slot.name}:"
    )
    for sender in result["senders"]:
        names = f" ({', '.join(sender['names'])})" if sender["names"] else ""
        typer.echo(f"\n  {sender['count']:>4}  {sender['sender']}{names}")
        for sample in sender["samples"]:
            date = format_datetime(sample.get("date")) or sample.get("date", "")
            typer.echo(f"        {date:<16}  {sample.get('subject') or '(no subject)'}")


@filters_app.command("list")
def filters_list(ctx: typer.Context, provider: str | None = provider_option()) -> None:
    """List the Gmail filters on one account."""
    slot = pick_slot(get_workspace(ctx), "email", provider, "email filters list")
    filters = _filter_call(slot.provider.list_filters)
    if not filters:
        typer.echo(f"No filters on {slot.name}.")
        return
    typer.echo(f"{len(filters)} filter(s) on {slot.name}:\n")
    for f in filters:
        _print_filter(f)


@filters_app.command("create")
def filters_create(
    ctx: typer.Context,
    from_addr: str | None = _from_opt(),
    to_addr: str | None = _to_opt(),
    subject: str | None = _subject_opt(),
    query: str | None = _fquery_opt(),
    has_attachment: bool = _attach_opt(),
    label: str | None = typer.Option(None, "--label", help="Label to apply (created if missing)"),
    skip_inbox: bool = typer.Option(False, "--skip-inbox", help="Archive matching mail"),
    mark_read: bool = typer.Option(False, "--mark-read", help="Mark matching mail read"),
    never_spam: bool = typer.Option(False, "--never-spam", help="Never send it to spam"),
    apply_existing: bool = typer.Option(
        False, "--apply-existing", help="Also label matching mail from the last --days days"
    ),
    days: int = typer.Option(90, "--days", "-d", help="Window for --apply-existing"),
    provider: str | None = provider_option(),
) -> None:
    """Create a Gmail filter (an identical existing filter is reused)."""
    from iobox.providers.base import FilterAction

    criteria = _filter_criteria(from_addr, to_addr, subject, query, has_attachment)
    action = FilterAction(
        add_label=label, remove_inbox=skip_inbox, mark_read=mark_read, never_spam=never_spam
    )
    slot = pick_slot(get_workspace(ctx), "email", provider, "email filters create")
    result = _filter_call(
        slot.provider.create_filter,
        criteria,
        action,
        apply_to_existing=apply_existing,
        days=days,
    )
    verb = "Created" if result.get("status") == "created" else "Already exists:"
    typer.echo(f"{verb} filter on {slot.name}")
    _print_filter(result)
    if "applied_count" in result:
        more = (
            " (limit reached; run again to label more)" if result.get("applied_truncated") else ""
        )
        typer.echo(
            f"Labelled {result['applied_count']} existing message(s) "
            f"from the last {result['applied_days']} days{more}."
        )


@filters_app.command("delete")
def filters_delete(
    ctx: typer.Context,
    filter_id: str = typer.Argument(..., help="Filter ID (from `iobox email filters list`)"),
    provider: str | None = provider_option(),
) -> None:
    """Delete a Gmail filter (mail it labelled keeps its labels)."""
    slot = pick_slot(get_workspace(ctx), "email", provider, "email filters delete")
    _filter_call(slot.provider.delete_filter, filter_id)
    typer.echo(f"Deleted filter {filter_id} on {slot.name}.")
