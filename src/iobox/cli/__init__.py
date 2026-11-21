"""
Command-line interface for iobox.

Every command acts on a workspace (``iobox space``): the active one, or the
one named with the global ``--space/-w``. Command groups live in the private
modules of this package: ``space``, ``email``, ``events`` and ``files``.
"""

from __future__ import annotations

import typer

from iobox import __version__
from iobox.cli import _email, _events, _files, _space
from iobox.cli._common import (
    HelpFirstGroup,
    enforce_mode,
    fail,
    format_datetime,
    get_workspace,
    max_option,
    warn_slot_errors,
)
from iobox.modes import AccessMode, get_mode_from_env

app = typer.Typer(
    help="Search, retrieve and export email, calendar events and files across accounts.",
    cls=HelpFirstGroup,
    no_args_is_help=True,
)
app.add_typer(_space.app, name="space")
app.add_typer(_email.app, name="email")
app.add_typer(_events.app, name="events")
app.add_typer(_files.app, name="files")

_TYPES = ("email", "event", "file")


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"iobox version {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    ctx: typer.Context,
    space: str | None = typer.Option(
        None, "--space", "-w", help="Workspace to use (default: the active one)"
    ),
    mode: str | None = typer.Option(
        None,
        "--mode",
        help="Highest access mode allowed: readonly, standard (default) or dangerous",
        envvar="IOBOX_MODE",
    ),
    version: bool = typer.Option(
        False,
        "--version",
        "-v",
        help="Show the version and exit",
        callback=_version_callback,
        is_eager=True,
    ),
) -> None:
    """Iobox — search, retrieve and export email, calendar events and files."""
    from dotenv import find_dotenv, load_dotenv

    from iobox.auth_policy import set_interactive_auth

    load_dotenv(find_dotenv(usecwd=True))
    # Only `space add` / `space login` sign in (and check the account that
    # signed in is the one requested); every other command uses saved tokens.
    set_interactive_auth(False)
    if mode is not None:
        try:
            resolved = AccessMode(mode.lower().strip())
        except ValueError:
            fail(f"Invalid mode '{mode}'. Must be one of: readonly, standard, dangerous")
    else:
        try:
            resolved = get_mode_from_env()
        except ValueError as exc:
            fail(str(exc))

    ctx.ensure_object(dict)
    ctx.obj["mode"] = resolved
    ctx.obj["space"] = space
    if ctx.invoked_subcommand is not None:
        enforce_mode(ctx.invoked_subcommand, resolved)


@app.command("version")
def version_command() -> None:
    """Show the version."""
    typer.echo(f"iobox version {__version__}")


@app.command("search")
def search(
    ctx: typer.Context,
    query: str = typer.Argument(..., help="Search text"),
    types: str = typer.Option(
        ",".join(_TYPES), "--types", "-t", help="Comma-separated: email,event,file"
    ),
    max_results: int = max_option(10),
) -> None:
    """Search email, calendar events and files across the whole workspace."""
    wanted = [t.strip() for t in types.split(",") if t.strip()]
    unknown = sorted(set(wanted) - set(_TYPES))
    if unknown or not wanted:
        fail(f"Unknown type(s) {', '.join(unknown) or '(none)'}; use email, event, file.")

    ws = get_workspace(ctx)
    results = ws.search(query, types=wanted, max_results_per_type=max_results)
    warn_slot_errors(ws)
    if not results:
        typer.echo("Nothing found.")
        return

    typer.echo(f"{'Type':<6} {'Date':<17} {'Title':<50} {'Account'}")
    typer.echo("-" * 95)
    for r in results:
        kind = r.get("resource_type", "")
        when = str(
            (r.get("start") if kind == "event" else r.get("modified_at") or r.get("created_at"))
            or ""
        )
        typer.echo(
            f"{kind:<6} {format_datetime(when):<17} "
            f"{(r.get('title') or '')[:50]:<50} {r.get('slot', '')}"
        )
        typer.echo(f"{'':<6} id: {r.get('id', '')}")


__all__ = ["app", "main"]
