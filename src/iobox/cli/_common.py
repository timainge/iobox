"""Shared helpers for the iobox CLI: mode gating, workspace/slot resolution, output."""

from __future__ import annotations

from pathlib import Path
from typing import Any, NoReturn

import typer
from typer.core import TyperGroup

from iobox.modes import CLI_COMMANDS_BY_MODE, AccessMode, required_mode
from iobox.workspace import ProviderSlot, Workspace, WorkspaceError, load_workspace


class HelpFirstGroup(TyperGroup):
    """Show a subcommand's ``--help`` even when the access mode would block it.

    Mode gating runs in the group callback, which click calls *before* parsing
    the subcommand's own arguments — so ``iobox --mode readonly email send
    --help`` would print the mode error. When a help flag is present, parse the
    target subcommand's arguments first: a real help request prints help and
    exits before anything runs. If ``--help`` was only an option *value*
    (e.g. ``send --body --help``), parsing doesn't exit and the normal gate
    applies.
    """

    def invoke(self, ctx: typer.Context) -> Any:  # type: ignore[override]
        args = [*getattr(ctx, "_protected_args", []), *ctx.args]
        if any(arg in ctx.help_option_names for arg in args):
            try:
                cmd_name, cmd, rest = self.resolve_command(ctx, list(args))
                if cmd is not None:
                    with cmd.make_context(cmd_name, rest, parent=ctx):
                        pass
            except typer.Exit:
                raise  # help was printed
            except typer.TyperException:
                pass  # not a help request after all; let normal handling report it
        return super().invoke(ctx)


def fail(message: str) -> NoReturn:
    """Print ``Error: message`` to stderr and exit 1."""
    typer.echo(f"Error: {message}", err=True)
    raise typer.Exit(code=1)


def root_obj(ctx: typer.Context) -> dict[str, Any]:
    """The dict the root callback stores (``mode``, ``space``)."""
    obj = ctx.find_root().obj
    return obj if isinstance(obj, dict) else {}


def global_mode(ctx: typer.Context) -> AccessMode:
    mode = root_obj(ctx).get("mode")
    return mode if isinstance(mode, AccessMode) else AccessMode.standard


def enforce_mode(cmd: str, mode: AccessMode) -> None:
    """Exit with an error if *cmd* is not allowed in the global *mode*.

    *cmd* is a top-level command name (``"search"``) or a qualified group
    subcommand (``"email send"``). The hint names the lowest mode allowing it.
    """
    if cmd in CLI_COMMANDS_BY_MODE[mode]:
        return
    required = required_mode(cmd, CLI_COMMANDS_BY_MODE)
    hint = f" Use --mode {required.value} to enable it." if required else ""
    fail(f"Command '{cmd}' is not allowed in '{mode.value}' mode.{hint}")


def gate(ctx: typer.Context, group: str) -> None:
    """Mode-gate the subcommand of a command group (``email``, ``events`` …)."""
    sub = ctx.invoked_subcommand
    if sub is not None:
        enforce_mode(f"{group} {sub}", global_mode(ctx))


def get_workspace(ctx: typer.Context) -> Workspace:
    """Load the workspace chosen with ``--space`` (or the active one)."""
    try:
        return load_workspace(root_obj(ctx).get("space"))
    except WorkspaceError as exc:
        fail(str(exc))


def check_slot_mode(slot: ProviderSlot, command: str) -> None:
    """Exit unless *slot*'s account mode allows *command* (e.g. ``"email send"``)."""
    required = required_mode(command, CLI_COMMANDS_BY_MODE)
    if required is None:
        return
    try:
        slot.require_mode(required.value, f"`iobox {command}`")
    except WorkspaceError as exc:
        fail(str(exc))


def pick_slot(ws: Workspace, kind: str, provider: str | None, command: str) -> ProviderSlot:
    """Resolve the one slot a single-item *command* acts on, checking its mode."""
    try:
        slot = ws.slot(kind, provider)
    except WorkspaceError as exc:
        fail(str(exc))
    check_slot_mode(slot, command)
    return slot


def check_slot_name(ws: Workspace, kind: str, provider: str | None) -> list[str] | None:
    """Validate an optional ``--provider`` for a fan-out; return the ``providers`` filter."""
    try:
        ws.check_slot_name(kind, provider)
    except WorkspaceError as exc:
        fail(str(exc))
    if not ws.slots(kind):
        fail(f"Workspace '{ws.name}' has no {kind} accounts configured.")
    return [provider] if provider else None


def warn_slot_errors(ws: Workspace) -> None:
    """Report slots that failed during fan-out, so partial results aren't mistaken for complete."""
    for slot, err in sorted(ws.last_errors.items()):
        typer.echo(f"Warning: {slot} failed: {err}", err=True)


def format_datetime(value: str | None) -> str:
    """Format an ISO 8601 or RFC 2822 date for display (``YYYY-MM-DD HH:MM``)."""
    if not value:
        return ""
    from iobox.workspace import to_utc_datetime

    dt = to_utc_datetime(value)
    if dt is None:
        return value[:16]
    if "T" in value or " " in value.strip():
        return dt.astimezone().strftime("%Y-%m-%d %H:%M")
    return dt.astimezone().strftime("%Y-%m-%d")


def confirm(prompt: str, yes: bool) -> None:
    """Ask *prompt* unless *yes*; exit quietly when declined."""
    if yes:
        return
    if not typer.confirm(prompt):
        typer.echo("Aborted.")
        raise typer.Exit()


def write_markdown(output: str, filename: str, content: str) -> Path:
    """Write *content* to ``output/filename`` (creating the directory)."""
    out_dir = Path(output)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / filename
    path.write_text(content, encoding="utf-8")
    return path


# Shared option declarations ---------------------------------------------------

PROVIDER_HELP = "Account (slot) to use — see `iobox space status`"


def provider_option() -> Any:
    return typer.Option(None, "--provider", help=PROVIDER_HELP)


def max_option(default: int) -> Any:
    return typer.Option(default, "--max", "-n", help="Maximum number of results")


def after_option(help_text: str = "Start date (YYYY-MM-DD); overrides --days") -> Any:
    return typer.Option(None, "--after", help=help_text)


def before_option() -> Any:
    return typer.Option(None, "--before", help="End date (YYYY-MM-DD, inclusive)")


def days_option(default: int) -> Any:
    return typer.Option(default, "--days", "-d", help="Days back to search")


def output_option() -> Any:
    return typer.Option(".", "--output", "-o", help="Output directory")


def yes_option() -> Any:
    return typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt")
