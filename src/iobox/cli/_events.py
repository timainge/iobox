"""``iobox events`` — calendar events across a workspace."""

from __future__ import annotations

from datetime import date, timedelta

import typer

from iobox.cli._common import (
    HelpFirstGroup,
    after_option,
    before_option,
    check_slot_name,
    confirm,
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
from iobox.providers.base import EventQuery
from iobox.utils import parse_ymd, resource_filename

app = typer.Typer(help="Calendar events.", cls=HelpFirstGroup, no_args_is_help=True)

_RSVP_RESPONSES = ("accepted", "declined", "tentative")


@app.callback()
def _events_callback(ctx: typer.Context) -> None:
    """Calendar events."""
    gate(ctx, "events")


@app.command("list")
def events_list(
    ctx: typer.Context,
    text: str | None = typer.Option(None, "--query", "-q", help="Only events matching this text"),
    days: int = typer.Option(30, "--days", "-d", help="Days back to start from"),
    after: str | None = after_option(),
    before: str | None = before_option(),
    max_results: int = max_option(25),
    provider: str | None = provider_option(),
) -> None:
    """List events from every calendar in the workspace (or one with --provider)."""
    # Calendar providers treat a date-only ``before`` as inclusive already.
    try:
        start = parse_ymd(after) if after else date.today() - timedelta(days=days)
        end = parse_ymd(before) if before else None
    except ValueError as exc:
        fail(str(exc))
    ws = get_workspace(ctx)
    providers = check_slot_name(ws, "calendar", provider)
    query = EventQuery(
        text=text,
        after=start.isoformat(),
        before=end.isoformat() if end else None,
        max_results=max_results,
    )
    events = ws.list_events(query, providers=providers)
    warn_slot_errors(ws)

    if not events:
        typer.echo("No events found.")
        return
    typer.echo(f"{'Title':<40} {'Start':<17} {'End':<17} {'Account'}")
    typer.echo("-" * 92)
    for ev in events:
        typer.echo(
            f"{(ev.get('title') or '')[:40]:<40} "
            f"{format_datetime(ev.get('start')):<17} "
            f"{format_datetime(ev.get('end')):<17} "
            f"{ev.get('slot', '')}"
        )
        typer.echo(f"{'':<4}id: {ev.get('id', '')}")


@app.command("get")
def events_get(
    ctx: typer.Context,
    event_id: str = typer.Argument(..., help="Event ID"),
    provider: str | None = provider_option(),
) -> None:
    """Print a calendar event as Markdown."""
    from iobox.processing.markdown import convert_event_to_markdown

    slot = pick_slot(get_workspace(ctx), "calendar", provider, "events get")
    try:
        event = slot.provider.get_event(event_id)
    except Exception as exc:
        fail(str(exc))
    typer.echo(convert_event_to_markdown(event))


@app.command("save")
def events_save(
    ctx: typer.Context,
    event_id: str = typer.Argument(..., help="Event ID"),
    output: str = output_option(),
    provider: str | None = provider_option(),
) -> None:
    """Save a calendar event as a Markdown file."""
    from iobox.processing.markdown import convert_event_to_markdown

    slot = pick_slot(get_workspace(ctx), "calendar", provider, "events save")
    try:
        event = slot.provider.get_event(event_id)
    except Exception as exc:
        fail(str(exc))
    filename = resource_filename(event.get("title"), event.get("id") or event_id, "event")
    path = write_markdown(output, filename, convert_event_to_markdown(event))
    typer.echo(f"Saved to {path}")


@app.command("create")
def events_create(
    ctx: typer.Context,
    title: str = typer.Option(..., "--title", "-t", help="Event title"),
    start: str = typer.Option(
        ..., "--start", help="Start (ISO 8601, or YYYY-MM-DD with --all-day)"
    ),
    end: str = typer.Option(..., "--end", help="End (ISO 8601, or YYYY-MM-DD with --all-day)"),
    attendee: list[str] = typer.Option([], "--attendee", "-a", help="Attendee email (repeatable)"),
    description: str | None = typer.Option(None, "--description", help="Description"),
    location: str | None = typer.Option(None, "--location", "-l", help="Location"),
    all_day: bool = typer.Option(False, "--all-day", help="All-day event"),
    provider: str | None = provider_option(),
) -> None:
    """Create a calendar event."""
    slot = pick_slot(get_workspace(ctx), "calendar", provider, "events create")
    try:
        event = slot.provider.create_event(
            title,
            start,
            end,
            all_day=all_day,
            description=description,
            location=location,
            attendees=attendee or None,
        )
    except Exception as exc:
        fail(str(exc))
    typer.echo(f"Created event '{event['title']}' on {slot.name} (id: {event['id']})")


@app.command("delete")
def events_delete(
    ctx: typer.Context,
    event_id: str = typer.Argument(..., help="Event ID"),
    yes: bool = yes_option(),
    provider: str | None = provider_option(),
) -> None:
    """Delete a calendar event."""
    slot = pick_slot(get_workspace(ctx), "calendar", provider, "events delete")
    confirm(f"Delete event '{event_id}' from {slot.name}?", yes)
    try:
        slot.provider.delete_event(event_id)
    except Exception as exc:
        fail(str(exc))
    typer.echo(f"Deleted event '{event_id}'.")


@app.command("rsvp")
def events_rsvp(
    ctx: typer.Context,
    event_id: str = typer.Argument(..., help="Event ID"),
    response: str = typer.Option(..., "--response", "-r", help="accepted | declined | tentative"),
    provider: str | None = provider_option(),
) -> None:
    """Respond to an event invitation."""
    if response not in _RSVP_RESPONSES:
        fail(f"Invalid response '{response}'. Choose from: {', '.join(_RSVP_RESPONSES)}")
    slot = pick_slot(get_workspace(ctx), "calendar", provider, "events rsvp")
    try:
        event = slot.provider.rsvp(event_id, response)
    except Exception as exc:
        fail(str(exc))
    typer.echo(f"RSVP '{response}' sent for '{event['title']}'.")
