"""``iobox space`` — workspaces and the accounts (service sessions) in them."""

from __future__ import annotations

import logging
from typing import Any

import typer

from iobox.cli._common import fail, root_obj
from iobox.space_config import ServiceEntry, SpaceConfig

logger = logging.getLogger(__name__)

app = typer.Typer(help="Manage workspaces and their accounts.", no_args_is_help=True)

_MODES = ("readonly", "standard", "dangerous")


# ── Helpers ───────────────────────────────────────────────────────────────────


def _target_space(ctx: typer.Context) -> str:
    """The space chosen with the global ``--space``, else the active space."""
    from iobox.space_config import get_active_space

    name = root_obj(ctx).get("space") or get_active_space()
    if not name:
        fail("No active space. Run `iobox space create NAME` first.")
    return str(name)


def _load_space_or_exit(name: str) -> SpaceConfig:
    """Load a space config, turning missing/invalid configs into a clean CLI error."""
    from iobox.space_config import load_space

    try:
        return load_space(name)
    except FileNotFoundError:
        fail(f"Space '{name}' not found. Run `iobox space list` to see spaces.")
    except ValueError as exc:
        fail(str(exc))


def _resolve_entry(config: SpaceConfig, ref: str) -> ServiceEntry:
    """Resolve a service session by number, id, slug or account email (exits on failure)."""
    if ref.isdigit():
        for svc in config.services:
            if svc.number == int(ref):
                return svc
        fail(f"No service session #{ref}. Space has {len(config.services)} session(s).")
    for svc in config.services:
        if ref in (svc.id, svc.slug):
            return svc
    by_account = [s for s in config.services if s.account.lower() == ref.strip().lower()]
    if len(by_account) == 1:
        return by_account[0]
    if by_account:
        numbers = ", ".join(str(s.number) for s in by_account)
        fail(f"'{ref}' is in the space more than once (#{numbers}); give the number.")
    fail(f"No service session matching '{ref}'.")


def _consent_options(no_browser: bool, port: int | None) -> Any:
    """Sign-in options from the CLI flags; an SSH session implies ``--no-browser``."""
    from iobox.auth_policy import ConsentOptions, in_remote_session

    if port is not None and not 1024 <= port <= 65535:
        fail("--port must be between 1024 and 65535.")
    if not no_browser and port is None and in_remote_session():
        typer.echo(
            "SSH session detected: printing the sign-in URL instead of opening a browser "
            "(use --port N to forward the redirect instead).",
            err=True,
        )
        no_browser = True
    return ConsentOptions(no_browser=no_browser, port=port)


def _no_browser_option() -> Any:
    return typer.Option(
        False,
        "--no-browser",
        help="Don't open a browser here: print the sign-in URL to open on any machine "
        "(Google: paste back the redirected URL; Microsoft: enter a device code). "
        "Automatic in an SSH session.",
    )


def _port_option() -> Any:
    return typer.Option(
        None,
        "--port",
        help="Catch the Google sign-in redirect on this fixed local port, to forward it "
        "from another machine (prints the `ssh -L` line).",
    )


def _google_authenticated_email(auth: Any, services: list[str]) -> str | None:
    """Return the email of the account the Google OAuth token belongs to.

    Uses whichever API the granted scopes allow: Gmail's ``getProfile``, else
    Drive's ``about``, else the primary calendar id. ``None`` if unknown.
    """
    try:
        if "email" in services:
            svc = auth.get_service("gmail", "v1")
            return svc.users().getProfile(userId="me").execute().get("emailAddress")
        if "drive" in services:
            svc = auth.get_service("drive", "v3")
            about = svc.about().get(fields="user").execute()
            return about.get("user", {}).get("emailAddress")
        if "calendar" in services:
            svc = auth.get_service("calendar", "v3")
            return svc.calendarList().get(calendarId="primary").execute().get("id")
    except Exception as exc:  # noqa: BLE001 — best-effort identity probe
        logger.warning("Could not determine authenticated Google account: %s", exc)
    return None


def _o365_authenticated_email(o365_account: Any) -> str | None:
    """Return the email of the account the Microsoft token belongs to (``None`` if unknown)."""
    try:
        user = o365_account.get_current_user_data()
        if user is not None:
            email = getattr(user, "mail", None) or getattr(user, "user_principal_name", None)
            if email:
                return str(email)
    except Exception as exc:  # noqa: BLE001 — best-effort identity probe
        logger.warning("Could not determine authenticated Microsoft account: %s", exc)
    return getattr(o365_account, "username", None)


def _verify_authenticated_account(entry: ServiceEntry, authed_email: str | None) -> None:
    """Ensure the account that signed in is the one requested.

    The requested account names the token directory, so a session for a
    *different* account (a typo, or picking the wrong account in the browser)
    would be stored under the wrong name. On mismatch the new token is
    discarded and ``ValueError`` raised.
    """
    expected = (entry.account or "").strip().lower()
    actual = (authed_email or "").strip().lower()
    if not actual:
        typer.echo(
            "Warning: could not verify the authenticated account; proceeding without a check.",
            err=True,
        )
        return
    if actual != expected:
        _delete_token_files(entry)
        raise ValueError(
            f"authenticated account '{authed_email}' does not match the requested "
            f"account '{entry.account}'. The token has been discarded — re-run and sign "
            f"in as '{entry.account}', or fix the account argument if it was a typo."
        )


def _authenticate_service_entry(entry: ServiceEntry, options: Any = None) -> None:
    """Run OAuth for a service session and check the signed-in account matches."""
    from iobox.auth_policy import ConsentOptions, set_interactive_auth

    opts = options or ConsentOptions()
    set_interactive_auth(True, opts)
    try:
        _sign_in(entry, opts)
    finally:
        set_interactive_auth(False)


def _sign_in(entry: ServiceEntry, options: Any = None) -> None:
    import iobox.space_config as sc
    from iobox.modes import get_google_scopes, tier_for_mode

    creds_dir = str(sc.IOBOX_HOME)
    authed_email: str | None = None
    if entry.service == "google":
        from iobox.providers.google.auth import GoogleAuth

        auth = GoogleAuth(
            account=entry.account,
            scopes=get_google_scopes(entry.scopes, entry.mode),
            credentials_dir=creds_dir,
            tier=tier_for_mode(entry.mode),
            # A sign-in asks for every scope, so it also picks up ones added
            # since the saved token was granted (e.g. Gmail filters).
            optional_scopes=(),
        )
        auth.get_credentials()
        authed_email = _google_authenticated_email(auth, entry.scopes)
    elif entry.service == "o365":
        from iobox.providers.o365.auth import MicrosoftAuth, get_microsoft_scopes

        ms_auth = MicrosoftAuth(
            account=entry.account,
            scopes=get_microsoft_scopes(entry.scopes, entry.mode),
            credentials_dir=creds_dir,
            mode=entry.mode,
            device_code=bool(options and options.no_browser),
        )
        authed_email = _o365_authenticated_email(ms_auth.get_account())
    _verify_authenticated_account(entry, authed_email)


def _delete_token_files(entry: ServiceEntry) -> bool:
    """Delete every token file for a service session; True if any was deleted."""
    from iobox.space_config import token_files_for

    deleted = False
    for path in token_files_for(entry):
        if path.exists():
            path.unlink()
            deleted = True
    return deleted


# ── Commands ──────────────────────────────────────────────────────────────────


@app.command("create")
def space_create(
    name: str = typer.Argument(..., help="Space name (e.g. 'personal', 'work')"),
) -> None:
    """Create a new space (it becomes active if none is)."""
    from iobox.space_config import (
        get_active_space,
        list_spaces,
        save_space,
        set_active_space,
        validate_space_name,
    )

    try:
        validate_space_name(name)
    except ValueError as exc:
        fail(str(exc))
    if name in list_spaces():
        fail(f"Space '{name}' already exists.")

    save_space(SpaceConfig(name=name, services=[]))
    if get_active_space() is None:
        set_active_space(name)
        typer.echo(f"Created space '{name}' and set it as active.")
    else:
        typer.echo(f"Created space '{name}'. Use `iobox space use {name}` to switch to it.")


@app.command("list")
def space_list() -> None:
    """List spaces."""
    from iobox.space_config import get_active_space, list_spaces

    spaces = list_spaces()
    if not spaces:
        typer.echo("No spaces found. Run `iobox space create NAME` to create one.")
        return
    active = get_active_space()
    for name in spaces:
        typer.echo(f"  {name}{' (active)' if name == active else ''}")


@app.command("use")
def space_use(name: str = typer.Argument(..., help="Space to make active")) -> None:
    """Set the active space."""
    from iobox.space_config import list_spaces, set_active_space

    available = list_spaces()
    if name not in available:
        fail(f"Space '{name}' not found. Available: {', '.join(available) or '(none)'}")
    set_active_space(name)
    typer.echo(f"Active space set to '{name}'.")


@app.command("status")
def space_status(ctx: typer.Context) -> None:
    """Show the accounts in the space, their slot names, modes and sign-in state."""
    import iobox.space_config as sc

    name = root_obj(ctx).get("space") or sc.get_active_space()
    if not name:
        typer.echo("No active space. Run `iobox space create NAME` to create one.")
        return
    config = _load_space_or_exit(name)
    marker = " (active)" if name == sc.get_active_space() else ""
    typer.echo(f"Space: {name}{marker}\n")
    if not config.services:
        typer.echo("No accounts yet. Run `iobox space add google|o365 ACCOUNT --email ...`.")
        return

    rows = [("#", "Account", "Slot", "Scopes", "Mode", "Status")]
    for svc in config.services:
        rows.append(
            (
                str(svc.number),
                f"{svc.service}:{svc.account}",
                svc.slug,
                ",".join(svc.scopes),
                svc.mode,
                "signed in" if sc.is_authenticated(svc) else "not signed in",
            )
        )
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    for i, row in enumerate(rows):
        typer.echo("  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip())
        if i == 0:
            typer.echo("  ".join("-" * w for w in widths))

    if any(not sc.is_authenticated(s) for s in config.services):
        typer.echo("\nSign in with `iobox space login N`.")
    if any(s.service == "google" for s in config.services):
        secrets = sc.google_client_secrets_file()
        if not secrets.exists():
            typer.echo(
                f"\nNote: no Google OAuth client at {secrets}; it is needed to sign in "
                "(set IOBOX_GOOGLE_CLIENT_SECRETS to use another path)."
            )


@app.command("add")
def space_add(
    ctx: typer.Context,
    service: str = typer.Argument(..., help="Service: 'google' or 'o365'"),
    account: str = typer.Argument(..., help="Account email address"),
    email: bool = typer.Option(False, "--email", help="Enable email"),
    calendar: bool = typer.Option(False, "--calendar", help="Enable calendar"),
    drive: bool = typer.Option(False, "--drive", help="Enable Google Drive files"),
    mode: str = typer.Option(
        "standard",
        "--mode",
        help="What iobox may do with this account: readonly, standard or dangerous "
        "(dangerous allows sending mail and deleting)",
    ),
    read: bool = typer.Option(False, "--read", help="Shorthand for --mode readonly"),
    no_browser: bool = _no_browser_option(),
    port: int | None = _port_option(),
) -> None:
    """Add an account to the space and sign in to it (opens a browser)."""
    from iobox.space_config import find_service, save_space, unique_slug

    service = service.lower().strip()
    if service not in ("google", "o365"):
        fail(f"Unknown service '{service}'. Must be 'google' or 'o365'.")
    mode = "readonly" if read else mode.lower().strip()
    if mode not in _MODES:
        fail(f"Invalid mode '{mode}'. Choose from: {', '.join(_MODES)}")
    scopes = [s for s, on in (("email", email), ("calendar", calendar), ("drive", drive)) if on]
    if not scopes:
        fail("Specify at least one of --email, --calendar, --drive.")
    if drive and service == "o365":
        fail("--drive is not yet supported for o365 accounts.")

    name = _target_space(ctx)
    config = _load_space_or_exit(name)
    existing = find_service(config, service, account)
    if existing is not None:
        fail(
            f"Service session #{existing.number} ({existing.service}/{existing.account}) "
            f"already exists in space '{name}'. Run `iobox space login {existing.number}` "
            f"to sign in again, `iobox space mode {existing.number} MODE` to change its "
            f"mode, or `iobox space remove {existing.number}` to re-add it with other scopes."
        )

    try:
        entry = ServiceEntry(
            number=max((s.number for s in config.services), default=0) + 1,
            service=service,  # type: ignore[arg-type]
            account=account,
            scopes=scopes,
            mode=mode,  # type: ignore[arg-type]
            slug=unique_slug(config, account),
        )
    except ValueError as exc:
        fail(str(exc))

    options = _consent_options(no_browser, port)
    typer.echo(f"Signing in... (service: {service}, account: {account})")
    try:
        _authenticate_service_entry(entry, options)
    except Exception as exc:
        fail(f"Authentication failed: {exc}")

    config.services.append(entry)
    save_space(config)
    typer.echo(f"Added #{entry.number} ({service}/{account}) to '{name}' — signed in ✓")
    typer.echo(f"  slot:   {entry.slug}")
    typer.echo(f"  mode:   {mode}")
    typer.echo(f"  scopes: {', '.join(scopes)}")


@app.command("mode")
def space_mode(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Account: number, id, slot name or email"),
    mode: str = typer.Argument(..., help="readonly, standard or dangerous"),
) -> None:
    """Change what iobox may do with an account."""
    from iobox.modes import tier_for_mode
    from iobox.space_config import save_space

    mode = mode.lower().strip()
    if mode not in _MODES:
        fail(f"Invalid mode '{mode}'. Choose from: {', '.join(_MODES)}")
    config = _load_space_or_exit(_target_space(ctx))
    entry = _resolve_entry(config, ref)
    old = entry.mode
    entry.mode = mode  # type: ignore[assignment]
    save_space(config)
    typer.echo(f"#{entry.number} ({entry.service}/{entry.account}): {old} → {mode}")
    if tier_for_mode(old) != tier_for_mode(mode):
        typer.echo(
            f"This needs a new sign-in with different permissions: `iobox space login {ref}`"
        )


@app.command("login")
def space_login(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Account: number, id, slot name or email"),
    no_browser: bool = _no_browser_option(),
    port: int | None = _port_option(),
) -> None:
    """Sign in to an account again (also grants permissions added since the last sign-in)."""
    entry = _resolve_entry(_load_space_or_exit(_target_space(ctx)), ref)
    options = _consent_options(no_browser, port)
    typer.echo(f"Signing in #{entry.number} ({entry.service}/{entry.account})...")
    try:
        _authenticate_service_entry(entry, options)
    except Exception as exc:
        fail(f"Authentication failed: {exc}")
    typer.echo("Signed in ✓")


@app.command("logout")
def space_logout(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Account: number, id, slot name or email"),
) -> None:
    """Delete an account's saved token (keeps it in the space)."""
    entry = _resolve_entry(_load_space_or_exit(_target_space(ctx)), ref)
    if _delete_token_files(entry):
        typer.echo(
            f"Token deleted for #{entry.number} ({entry.service}/{entry.account}). "
            "Run `iobox space login` to sign in again."
        )
    else:
        typer.echo(f"No token found for #{entry.number} ({entry.service}/{entry.account}).")


@app.command("remove")
def space_remove(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Account: number, id, slot name or email"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt"),
) -> None:
    """Remove an account from the space (its token stays until `space logout`)."""
    from iobox.space_config import save_space

    config = _load_space_or_exit(_target_space(ctx))
    entry = _resolve_entry(config, ref)
    if not yes and not typer.confirm(f"Remove #{entry.number} ({entry.service}/{entry.account})?"):
        typer.echo("Aborted.")
        raise typer.Exit()
    config.services = [s for s in config.services if s.number != entry.number]
    save_space(config)
    typer.echo(f"Removed #{entry.number} ({entry.service}/{entry.account}).")
