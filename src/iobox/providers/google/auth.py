"""
Google authentication for iobox — OAuth credential manager and Gmail helpers.

``GoogleAuth`` manages one OAuth token per (account, tier) pair and is shared
across Gmail, Calendar, and Drive providers for the same account.

The higher-level functions (``get_gmail_service``, ``check_auth_status``, etc.)
wrap ``GoogleAuth`` with the legacy single-account behaviour used by the CLI and
MCP server.

Usage::

    from iobox.providers.google.auth import GoogleAuth
    from iobox.modes import get_google_scopes

    scopes = get_google_scopes(["email", "calendar", "drive"], "readonly")
    auth = GoogleAuth(account="tim@gmail.com", scopes=scopes, tier="readonly")
    calendar_service = auth.get_service("calendar", "v3")
    drive_service = auth.get_service("drive", "v3")
    gmail_service = auth.get_service("gmail", "v1")
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from iobox.accounts import get_active_account
from iobox.auth_policy import require_interactive_auth
from iobox.modes import SCOPE_IMPLIES, SCOPES_BY_MODE, AccessMode, get_mode_from_env
from iobox.providers.token_store import (
    FilesystemTokenStore,
    TokenStore,
    ensure_private_dir,
    write_private_file,
)

load_dotenv()

logger = logging.getLogger(__name__)


# ── GoogleAuth ────────────────────────────────────────────────────────────────


class GoogleAuth:
    """Shared OAuth credential manager for all Google services.

    One instance per ``(account, tier)`` — handles Gmail, Calendar, and Drive
    with a single token file.  Providers call :meth:`get_service` to obtain an
    authenticated ``googleapiclient`` service without managing credentials
    themselves.

    Args:
        account: Account identifier used for token namespacing (e.g.
            ``"tim@gmail.com"``).  Defaults to ``"default"`` for backward
            compatibility.
        scopes: OAuth scope strings to request.  Build with
            :func:`iobox.modes.get_google_scopes`.
        credentials_dir: Base directory for credential and token files.
            Defaults to the iobox home (``~/.iobox`` or ``$IOBOX_HOME``).
        tier: Token-file tier — ``"readonly"`` or ``"standard"``.  Determines
            the filename ``token_{tier}.json``.  Defaults to ``"readonly"``.
    """

    def __init__(
        self,
        account: str = "default",
        scopes: list[str] | None = None,
        credentials_dir: str | None = None,
        tier: str = "readonly",
        token_store: TokenStore | None = None,
    ) -> None:
        from iobox.space_config import validate_account

        # The account names a directory under tokens/; reject path-like values.
        self.account = validate_account(account)
        self.scopes: list[str] = scopes or []
        self.tier = tier
        import iobox.space_config as sc

        self.credentials_dir = Path(credentials_dir) if credentials_dir else sc.IOBOX_HOME
        # Default store preserves legacy on-disk layout. Server callers inject
        # a Postgres-backed store scoped to the request's authenticated user.
        self.token_store: TokenStore = token_store or FilesystemTokenStore(self.credentials_dir)
        self._credentials: Credentials | None = None
        # Workspace fan-out runs providers on worker threads that share one
        # GoogleAuth per (account, mode); serialise load/refresh/consent so it
        # happens once and the token file is not written concurrently.
        self._lock = threading.RLock()

    # ── Path properties ───────────────────────────────────────────────────────

    @property
    def token_path(self) -> Path:
        """Full path to the token file for this (account, tier) pair."""
        ensure_private_dir(self.credentials_dir / "tokens")
        token_dir = ensure_private_dir(self.credentials_dir / "tokens" / self.account)
        return token_dir / f"token_{self.tier}.json"

    @property
    def credentials_file(self) -> Path:
        """Path to the Google OAuth client credentials JSON file.

        ``IOBOX_GOOGLE_CLIENT_SECRETS`` overrides the default of
        ``credentials.json`` in :attr:`credentials_dir`.
        """
        from iobox.space_config import google_client_secrets_file

        return google_client_secrets_file(self.credentials_dir)

    # ── Core auth methods ─────────────────────────────────────────────────────

    def get_credentials(self) -> Credentials:
        """Return valid OAuth credentials, refreshing or re-authenticating as needed.

        * The cached token is loaded with the scopes it was actually granted
          (not the requested ones) and is used only if those cover
          :attr:`scopes` — implied scopes count, e.g. ``gmail.modify`` covers
          ``gmail.readonly``. Otherwise the consent flow runs for the full set.
        * In the ``readonly`` tier a broader ``standard`` token is accepted
          when no usable readonly token exists.
        * A refresh token the server rejects (revoked/expired) is discarded and
          the consent flow runs again.

        Thread-safe: concurrent callers sharing this instance wait for a single
        load/refresh/consent rather than each doing their own.
        """
        with self._lock:
            return self._get_credentials_locked()

    def _get_credentials_locked(self) -> Credentials:
        if self._credentials and self._credentials.valid:
            return self._credentials

        creds: Credentials | None = None
        refresh_failed = False
        loaded_tier = self.tier
        candidate_tiers = [self.tier] + (["standard"] if self.tier == "readonly" else [])
        for tier in candidate_tiers:
            token_info = self.token_store.load(self.account, tier)
            if token_info is None:
                continue
            logger.info("Loading existing credentials for account=%s tier=%s", self.account, tier)
            granted = _token_scopes(token_info)
            if granted is not None and not _scopes_cover(granted, self.scopes):
                logger.warning(
                    "Stored token for account=%s tier=%s lacks scopes %s; re-authorising",
                    self.account,
                    tier,
                    sorted(set(self.scopes) - _expand_scopes(granted)),
                )
                continue
            # Keep the token's own granted scopes when it records them; fall
            # back to the requested set only for tokens that don't.
            creds = Credentials.from_authorized_user_info(  # type: ignore[no-untyped-call]
                self._with_current_client_secret(token_info),
                None if granted is not None else self.scopes,
            )
            loaded_tier = tier
            break

        if creds is not None and not creds.valid:
            if creds.expired and creds.refresh_token:
                logger.info("Refreshing expired credentials")
                try:
                    creds.refresh(Request())
                except RefreshError as exc:
                    if _is_client_error(exc):
                        # The OAuth *client* was rejected (e.g. a rotated secret),
                        # not the user's grant: keep the token and say so.
                        raise RuntimeError(
                            f"Google rejected the OAuth client while refreshing the token for "
                            f"{self.account} ({exc}). Check that {self.credentials_file} is the "
                            "current client (download it again from Google Cloud Console); "
                            "the saved token was kept."
                        ) from exc
                    logger.warning(
                        "Refresh token for account=%s was rejected (%s); discarding it",
                        self.account,
                        exc,
                    )
                    self.token_store.delete(self.account, loaded_tier)
                    creds = None
                    refresh_failed = True
                else:
                    self._save(loaded_tier, creds)
            else:
                creds = None

        if creds is None:
            creds = self._run_consent_flow(refresh_failed)
            self._save(self.tier, creds)

        self._credentials = creds
        return creds

    def _with_current_client_secret(self, token_info: dict[str, Any]) -> dict[str, Any]:
        """Use the client secret from :attr:`credentials_file` when it is for the same client.

        A token records the client id and secret it was issued with. If the
        secret has since been rotated, refreshing with the stored one fails
        with ``invalid_client`` even though the grant itself is fine.
        """
        client = _read_client_secrets(self.credentials_file)
        if (
            client
            and client.get("client_id") == token_info.get("client_id")
            and client.get("client_secret")
            and client["client_secret"] != token_info.get("client_secret")
        ):
            logger.info(
                "Using the client secret from %s for %s", self.credentials_file, self.account
            )
            return {**token_info, "client_secret": client["client_secret"]}
        return token_info

    def _save(self, tier: str, creds: Credentials) -> None:
        logger.info("Saving credentials for account=%s tier=%s", self.account, tier)
        self.token_store.save(self.account, tier, json.loads(creds.to_json()))  # type: ignore[no-untyped-call]

    def _run_consent_flow(self, refresh_failed: bool = False) -> Credentials:
        creds_file = self.credentials_file
        if not creds_file.exists():
            msg = (
                f"Google OAuth client file not found at {creds_file}. Download a "
                "'Desktop app' OAuth client JSON from Google Cloud Console "
                "(APIs & Services > Credentials) and save it there, or point "
                "IOBOX_GOOGLE_CLIENT_SECRETS at it."
            )
            if refresh_failed:
                msg = (
                    f"The saved Google token for {self.account} was revoked or has expired "
                    "and could not be refreshed. Run `iobox space login` to re-authorise. " + msg
                )
            raise FileNotFoundError(msg)
        require_interactive_auth(self.account)
        logger.info(f"Initiating OAuth flow with credentials from {creds_file}")
        flow = InstalledAppFlow.from_client_secrets_file(str(creds_file), self.scopes)
        creds: Credentials = flow.run_local_server(port=0)
        return creds

    def get_service(self, api: str, version: str) -> Any:
        """Return an authenticated ``googleapiclient`` service.

        Args:
            api: Google API name, e.g. ``"gmail"``, ``"calendar"``, ``"drive"``.
            version: API version string, e.g. ``"v1"``, ``"v3"``.
        """
        creds = self.get_credentials()
        return build(api, version, credentials=creds)


def _read_client_secrets(path: Path) -> dict[str, Any] | None:
    """Return the ``installed``/``web`` section of an OAuth client file, or None."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    section = data.get("installed") or data.get("web") if isinstance(data, dict) else None
    return section if isinstance(section, dict) else None


def _is_client_error(exc: RefreshError) -> bool:
    """True when Google rejected the OAuth client rather than the user's grant."""
    text = str(exc).lower()
    return "invalid_client" in text or "unauthorized_client" in text


# ── Legacy module-level state (used by get_gmail_service / check_auth_status) ─

# Active mode – set via set_active_mode() before first auth call.
_active_mode: AccessMode | None = None


def set_active_mode(mode: AccessMode) -> None:
    """Set the active access mode (called early by CLI / MCP entry-point)."""
    global _active_mode
    _active_mode = mode


def get_active_scopes() -> list[str]:
    """Return the Gmail API scopes for the currently active mode."""
    mode = _active_mode if _active_mode is not None else get_mode_from_env()
    return SCOPES_BY_MODE[mode]


# Gmail implications come from ``modes.SCOPE_IMPLIES``; Calendar and Drive
# full-access scopes likewise cover their ``.readonly`` counterparts.
_GOOGLE_SCOPE_IMPLIES: dict[str, set[str]] = {
    **SCOPE_IMPLIES,
    "https://www.googleapis.com/auth/calendar": {
        "https://www.googleapis.com/auth/calendar.readonly",
    },
    "https://www.googleapis.com/auth/drive": {
        "https://www.googleapis.com/auth/drive.readonly",
    },
}


def _expand_scopes(scopes: set[str]) -> set[str]:
    """Expand a set of scopes with any implied scopes."""
    expanded = set(scopes)
    for scope in scopes:
        expanded |= _GOOGLE_SCOPE_IMPLIES.get(scope, set())
    return expanded


def _scopes_cover(granted: set[str], required: list[str] | set[str]) -> bool:
    """Return True when ``granted`` (plus implied scopes) includes all of ``required``."""
    return set(required).issubset(_expand_scopes(set(granted)))


def _token_scopes(token_info: dict[str, Any]) -> set[str] | None:
    """Return the granted scopes recorded in a token dict, or None if absent."""
    raw = token_info.get("scopes")
    if raw is None:
        raw = token_info.get("scope")
    if not raw:
        return None
    if isinstance(raw, str):
        return set(raw.split())
    return set(raw)


# Keep SCOPES as a module-level alias for backward compatibility in tests.
SCOPES = SCOPES_BY_MODE[AccessMode.standard]

# Credential paths from environment variables or defaults.
CREDENTIALS_DIR = os.getenv("CREDENTIALS_DIR", os.getcwd())
CREDENTIALS_FILE = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "credentials.json")
TOKEN_FILE = os.getenv("GMAIL_TOKEN_FILE", "token.json")

CREDENTIALS_PATH = os.path.join(CREDENTIALS_DIR, CREDENTIALS_FILE)
TOKEN_PATH = os.path.join(CREDENTIALS_DIR, TOKEN_FILE)

# ---------------------------------------------------------------------------
# Multi-profile token helpers
# ---------------------------------------------------------------------------

_SCOPE_TIER_MAP: dict[AccessMode, str] = {
    AccessMode.readonly: "readonly",
    AccessMode.standard: "standard",
    AccessMode.dangerous: "standard",
}


def _scope_tier_for_mode(mode: AccessMode) -> str:
    """Return the scope tier name ('readonly' or 'standard') for a given mode."""
    return _SCOPE_TIER_MAP[mode]


def _get_token_dir(account: str) -> str:
    """Return the directory path for an account's tokens."""
    from iobox.space_config import validate_account

    return os.path.join(CREDENTIALS_DIR, "tokens", validate_account(account))


def _get_token_path(account: str, scope_tier: str) -> str:
    """Return the full path to a token file: tokens/{account}/token_{tier}.json."""
    return os.path.join(_get_token_dir(account), f"token_{scope_tier}.json")


def _is_custom_token_file() -> bool:
    """Check whether the user has explicitly overridden GMAIL_TOKEN_FILE."""
    return os.getenv("GMAIL_TOKEN_FILE", "token.json") != "token.json"


def _maybe_migrate_legacy_token(account: str) -> None:
    """One-time migration: copy legacy token.json into the appropriate tier file."""
    if account != "default":
        return

    legacy_path = os.path.join(CREDENTIALS_DIR, "token.json")
    if not os.path.exists(legacy_path):
        return

    token_dir = _get_token_dir(account)
    if os.path.isdir(token_dir) and any(f.startswith("token_") for f in os.listdir(token_dir)):
        return

    try:
        creds = Credentials.from_authorized_user_file(legacy_path)  # type: ignore[no-untyped-call]
    except Exception:
        logger.warning("Could not read legacy token.json for migration; skipping.")
        return

    tier = "standard"
    if creds.scopes:
        has_modify = any("gmail.modify" in s for s in creds.scopes)
        has_compose = any("gmail.compose" in s for s in creds.scopes)
        if not has_modify and not has_compose:
            tier = "readonly"

    ensure_private_dir(os.path.dirname(token_dir))
    ensure_private_dir(token_dir)
    dest = _get_token_path(account, tier)
    with open(legacy_path) as fh:
        write_private_file(dest, fh.read())
    logger.info(f"Migrated legacy token.json → {dest}")


def _resolve_token(account: str, mode: AccessMode) -> tuple[str | None, str]:
    """Determine which token file to load and where to save a new one."""
    tier = _scope_tier_for_mode(mode)
    save_path = _get_token_path(account, tier)

    exact = _get_token_path(account, tier)
    if os.path.exists(exact):
        return exact, save_path

    if tier == "readonly":
        broader = _get_token_path(account, "standard")
        if os.path.exists(broader):
            return broader, save_path

    return None, save_path


def _refresh_or_reauthorise(
    creds: Credentials | None, scopes: list[str], token_path: str | None
) -> Credentials:
    """Refresh ``creds`` if possible, else run the consent flow.

    A refresh token rejected by Google (``RefreshError``) is removed from
    ``token_path`` before falling back to the consent flow.
    """
    refresh_failed = False
    if creds and creds.expired and creds.refresh_token:
        logger.info("Refreshing expired credentials")
        try:
            creds.refresh(Request())
            return creds
        except RefreshError as exc:
            logger.warning("Refresh token was rejected (%s); discarding it", exc)
            refresh_failed = True
            if token_path and os.path.exists(token_path):
                os.remove(token_path)

    logger.info(f"Initiating OAuth flow with credentials from {CREDENTIALS_PATH}")
    if not os.path.exists(CREDENTIALS_PATH):
        msg = (
            f"Credentials file not found at {CREDENTIALS_PATH}. "
            "Please download OAuth 2.0 Client ID JSON from Google Cloud Console."
        )
        if refresh_failed:
            msg = (
                "The saved Google token was revoked or has expired and could not be "
                "refreshed. Run `iobox space login` to re-authorise. " + msg
            )
        raise FileNotFoundError(msg)
    require_interactive_auth(get_active_account())
    flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_PATH, scopes)
    new_creds: Credentials = flow.run_local_server(port=0)
    return new_creds


def get_gmail_service() -> Any:
    """Authenticate with Gmail API and return a service object."""
    scopes = get_active_scopes()
    mode = _active_mode if _active_mode is not None else get_mode_from_env()

    if _is_custom_token_file():
        return _get_service_legacy(scopes)

    account = get_active_account()
    _maybe_migrate_legacy_token(account)
    load_path, save_path = _resolve_token(account, mode)

    creds = None
    if load_path is not None:
        logger.info(f"Loading existing credentials from {load_path}")
        creds = Credentials.from_authorized_user_file(load_path, scopes)  # type: ignore[no-untyped-call]

        if creds and creds.valid and hasattr(creds, "scopes") and creds.scopes:
            required = set(scopes)
            current = _expand_scopes(set(creds.scopes))
            if not required.issubset(current):
                logger.warning("Scope upgrade required. Creating new token file...")
                creds = None

    if not creds or not creds.valid:
        creds = _refresh_or_reauthorise(creds, scopes, load_path)
        logger.info(f"Saving credentials to {save_path}")
        write_private_file(save_path, creds.to_json())  # type: ignore[no-untyped-call]

    logger.info("Successfully authenticated with Gmail API")
    return build("gmail", "v1", credentials=creds)


def _get_service_legacy(scopes: list[str]) -> Any:
    """Legacy single-file token behavior when GMAIL_TOKEN_FILE is explicitly set."""
    creds = None
    if os.path.exists(TOKEN_PATH):
        logger.info(f"Loading existing credentials from {TOKEN_PATH}")
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, scopes)  # type: ignore[no-untyped-call]

        if creds and creds.valid and hasattr(creds, "scopes") and creds.scopes:
            required = set(scopes)
            current = _expand_scopes(set(creds.scopes))
            if not required.issubset(current):
                logger.warning("Scope upgrade required. Re-authenticating...")
                os.remove(TOKEN_PATH)
                creds = None

    if not creds or not creds.valid:
        creds = _refresh_or_reauthorise(creds, scopes, TOKEN_PATH)
        logger.info(f"Saving credentials to {TOKEN_PATH}")
        write_private_file(TOKEN_PATH, creds.to_json())  # type: ignore[no-untyped-call]

    logger.info("Successfully authenticated with Gmail API")
    return build("gmail", "v1", credentials=creds)


def get_gmail_credentials(
    account: str = "default",
    mode: str = "standard",
    credentials_dir: str | None = None,
) -> Credentials:
    """Return valid Gmail OAuth credentials via ``GoogleAuth``."""
    from iobox.modes import _tier_for_mode, get_google_scopes

    scopes = get_google_scopes(["email"], mode)
    tier = _tier_for_mode(mode)
    auth = GoogleAuth(
        account=account,
        scopes=scopes,
        credentials_dir=credentials_dir or CREDENTIALS_DIR,
        tier=tier,
    )
    return auth.get_credentials()


def get_authenticated_service(
    account: str = "default",
    mode: str = "standard",
    credentials_dir: str | None = None,
) -> Any:
    """Return an authenticated Gmail API service via ``GoogleAuth``."""
    from iobox.modes import _tier_for_mode, get_google_scopes

    scopes = get_google_scopes(["email"], mode)
    tier = _tier_for_mode(mode)
    auth = GoogleAuth(
        account=account,
        scopes=scopes,
        credentials_dir=credentials_dir or CREDENTIALS_DIR,
        tier=tier,
    )
    return auth.get_service("gmail", "v1")


def get_gmail_profile(service: Any) -> dict[str, Any]:
    """Get Gmail profile info including email address and mailbox stats."""
    result: dict[str, Any] = service.users().getProfile(userId="me").execute()
    return result


def check_auth_status() -> dict[str, Any]:
    """Check the status of Gmail API authentication."""
    mode = _active_mode if _active_mode is not None else get_mode_from_env()
    scopes = get_active_scopes()

    if _is_custom_token_file():
        effective_token_path = TOKEN_PATH
    else:
        account = get_active_account()
        _maybe_migrate_legacy_token(account)
        load_path, _ = _resolve_token(account, mode)
        effective_token_path = load_path or ""

    status = {
        "authenticated": False,
        "credentials_file_exists": os.path.exists(CREDENTIALS_PATH),
        "token_file_exists": effective_token_path is not None
        and os.path.exists(effective_token_path),
        "credentials_path": CREDENTIALS_PATH,
        "token_path": effective_token_path
        or _get_token_path(get_active_account(), _scope_tier_for_mode(mode)),
    }

    if status["token_file_exists"]:
        try:
            assert effective_token_path is not None
            creds = Credentials.from_authorized_user_file(effective_token_path, scopes)  # type: ignore[no-untyped-call]
            status["authenticated"] = creds.valid
            status["expired"] = creds.expired if hasattr(creds, "expired") else False
            status["has_refresh_token"] = (
                bool(creds.refresh_token) if hasattr(creds, "refresh_token") else False
            )
        except Exception as e:
            logger.error(f"Error checking token file: {e}")
            status["error"] = str(e)

    return status
