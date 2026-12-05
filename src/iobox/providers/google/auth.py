"""
Google authentication for iobox — the OAuth credential manager.

``GoogleAuth`` manages one OAuth token per (account, tier) pair and is shared
across the Gmail, Calendar, and Drive providers for the same account.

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
import socket
import sys
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from iobox.auth_policy import ConsentOptions, consent_options, require_interactive_auth
from iobox.modes import OPTIONAL_SCOPES, SCOPE_IMPLIES
from iobox.providers.token_store import (
    FilesystemTokenStore,
    TokenStore,
    ensure_private_dir,
)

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
            ``"tim@gmail.com"``).
        scopes: OAuth scope strings to request.  Build with
            :func:`iobox.modes.get_google_scopes`.
        credentials_dir: Base directory for credential and token files.
            Defaults to the iobox home (``~/.iobox`` or ``$IOBOX_HOME``).
        tier: Token-file tier — ``"readonly"`` or ``"standard"``.  Determines
            the filename ``token_{tier}.json``.  Defaults to ``"readonly"``.
        optional_scopes: Scopes requested at consent that a saved token may
            lack and still be used (default :data:`iobox.modes.OPTIONAL_SCOPES`).
            Operations needing one check :meth:`has_scope`. Pass an empty set
            to insist on every scope (``iobox space login`` does, so a sign-in
            picks up scopes added since the token was granted).
    """

    def __init__(
        self,
        account: str,
        scopes: list[str] | None = None,
        credentials_dir: str | None = None,
        tier: str = "readonly",
        token_store: TokenStore | None = None,
        optional_scopes: Iterable[str] | None = None,
    ) -> None:
        from iobox.space_config import validate_account

        # The account names a directory under tokens/; reject path-like values.
        self.account = validate_account(account)
        self.scopes: list[str] = scopes or []
        self.optional_scopes: frozenset[str] = (
            OPTIONAL_SCOPES if optional_scopes is None else frozenset(optional_scopes)
        )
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
            required = [s for s in self.scopes if s not in self.optional_scopes]
            if granted is not None and not _scopes_cover(granted, required):
                logger.warning(
                    "Stored token for account=%s tier=%s lacks scopes %s; re-authorising",
                    self.account,
                    tier,
                    sorted(set(required) - _expand_scopes(granted)),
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

    def granted_scopes(self) -> set[str] | None:
        """Scopes the loaded token was granted (with implied ones); None if unrecorded."""
        creds = self.get_credentials()
        raw = getattr(creds, "granted_scopes", None) or creds.scopes
        if not raw:
            return None
        return _expand_scopes(set(raw))

    def has_scope(self, scope: str) -> bool:
        """Whether the saved sign-in includes *scope*. Unknown grants count as yes;
        the API then reports a missing permission itself."""
        granted = self.granted_scopes()
        return granted is None or scope in granted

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
        return _run_flow(flow, consent_options())

    def get_service(self, api: str, version: str) -> Any:
        """Return an authenticated ``googleapiclient`` service.

        Args:
            api: Google API name, e.g. ``"gmail"``, ``"calendar"``, ``"drive"``.
            version: API version string, e.g. ``"v1"``, ``"v3"``.
        """
        creds = self.get_credentials()
        return build(api, version, credentials=creds)


# ── Consent flows ─────────────────────────────────────────────────────────────

#: Redirect target for the paste-back flow. Nothing needs to listen there: the
#: browser shows "can't connect", and the person copies the URL it was sent to.
PASTE_REDIRECT_URI = "http://localhost:8085/"

# ``prompt=consent`` makes Google return a refresh token on every sign-in,
# including re-consent for an account that has signed in before.
_AUTH_PARAMS: dict[str, str] = {"access_type": "offline", "prompt": "consent"}


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _run_flow(flow: Any, opts: ConsentOptions) -> Credentials:
    """Run the consent flow the way *opts* asks (see :class:`ConsentOptions`)."""
    if opts.no_browser and opts.port is None:
        return _paste_back_flow(flow)
    if opts.port is not None:
        host = socket.gethostname()
        _say(
            f"Waiting for the sign-in redirect on localhost:{opts.port}.\n"
            f"From the machine with the browser, forward the port first:\n\n"
            f"    ssh -N -L {opts.port}:localhost:{opts.port} {host}\n"
        )
    creds: Credentials = flow.run_local_server(
        host="localhost",
        port=opts.port or 0,
        open_browser=not opts.no_browser,
        authorization_prompt_message="Open this URL in a browser to sign in:\n\n    {url}\n",
        **_AUTH_PARAMS,
    )
    return creds


def _paste_back_flow(flow: Any) -> Credentials:
    """Sign in with the browser on another machine: print a URL, read back the redirect."""
    flow.redirect_uri = PASTE_REDIRECT_URI
    url, state = flow.authorization_url(**_AUTH_PARAMS)
    _say(
        "Open this URL in a browser on any machine and sign in:\n\n"
        f"    {url}\n\n"
        f"Google then sends the browser to {PASTE_REDIRECT_URI}..., which will fail to load.\n"
        "Copy the full address from the browser's address bar and paste it here."
    )
    response = input("Redirected URL: ").strip()
    flow.fetch_token(code=_code_from_redirect(response, state))
    creds: Credentials = flow.credentials
    return creds


def _code_from_redirect(response: str, state: str) -> str:
    """Extract the authorisation code from a pasted redirect URL (or a bare code)."""
    if not response:
        raise ValueError("No redirect URL was pasted; sign-in cancelled.")
    if "://" not in response and "code=" not in response:
        return response  # a bare code
    query = parse_qs(urlparse(response).query if "://" in response else response)
    if "error" in query:
        raise ValueError(f"Google refused the sign-in: {query['error'][0]}")
    if query.get("state", [state])[0] != state:
        raise ValueError(
            "The pasted URL is from a different sign-in attempt (state mismatch); try again."
        )
    codes = query.get("code")
    if not codes:
        raise ValueError("The pasted URL has no authorisation code in it.")
    return codes[0]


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


# ── Scope helpers ─────────────────────────────────────────────────────────────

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
