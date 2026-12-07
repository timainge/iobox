# Changelog

## 0.8.0

Workspace-only. The single-account mode (`CREDENTIALS_DIR` / `IOBOX_ACCOUNT` / `IOBOX_PROVIDER`, top-level email commands, MCP fallback to one Gmail account) is gone: every CLI command and MCP tool acts on a workspace, and all state lives in one place. See `docs/content/reference/migrating-0.8.md`.

**Breaking — CLI**

| 0.7 | 0.8 |
|---|---|
| `iobox search -q Q` | `iobox email search Q` (top-level `iobox search Q` now searches email, events and files) |
| `iobox save --message-id ID` / `--thread-id T` / `-q Q` | `iobox email save ID` / `--thread T` / `-q Q` |
| `iobox send`, `iobox forward --message-id ID` | `iobox email send`, `iobox email forward ID` |
| `iobox draft-create/-list/-send/-delete --draft-id D` | `iobox email draft create/list/send D/delete D` |
| `iobox label --message-id ID …` | `iobox email label ID …` |
| `iobox trash --message-id ID [--untrash]` | `iobox email trash ID` / `iobox email untrash ID` |
| `iobox auth-status` | `iobox space status` |
| `iobox workspace use/status` | `iobox space use/status` (`-w` is now global: `iobox -w NAME …`) |
| global `--provider gmail|outlook`, `--account` | removed; pick an account with `--provider SLOT` |
| `files list --query Q` | `files list Q` |
| `-m/--max-results`, `--max` | `-n/--max` |
| `-s/--start-date`, `-e/--end-date` | `--after`, `--before` (inclusive) |
| `-o/--output-dir` | `-o/--output` |
| `--download-attachments`, `--html-preferred` | `--attachments`, `--plain` |
| `files delete` (standard) | `files delete` needs `dangerous`; `email untrash` needs only `standard` |

- Single-item commands no longer silently use the first account: with several accounts of a kind they ask for `--provider`. Batch commands (`-q`) search every account and act on each message through its own account. Batch label/trash/forward ask for confirmation unless `-y`.
- Each account has a mode (`space add --mode readonly|standard|dangerous`, changed with the new `iobox space mode`); an operation needs both the global `--mode` and the account's mode. Accounts added as `standard` must be switched with `iobox space mode N dangerous` before sending mail.
- Only `iobox space add` / `iobox space login` open a browser to sign in (and they check the account that signed in is the one requested). Other commands report "run `iobox space login`" instead of starting a consent flow mid-command.

**Breaking — MCP tools**

| 0.7 | 0.8 |
|---|---|
| `search_gmail` | `search_emails` |
| `list_gmail_drafts`, `create_gmail_draft`, `send_gmail_draft`, `delete_gmail_draft` | `list_drafts`, `create_draft`, `send_draft`, `delete_draft` |
| `forward_gmail`, `batch_forward_gmail` | `forward_email`, `batch_forward_emails` |
| `trash_gmail`, `untrash_gmail`, `batch_trash_gmail` | `trash_email`, `untrash_email`, `batch_trash_emails` |
| `batch_modify_gmail_labels` | `batch_modify_labels` |
| `check_auth`, `workspace_auth_status` | `auth_status(workspace=None, live=False)` |
| `get_active_workspace` | `list_workspaces` (returns `active`) |

- No workspace is an error (no fallback to a single Gmail account). Single-item tools need `provider=` when several accounts of that kind exist; batch tools fan out across accounts; all batch tools take `start_date`/`end_date`; `end_date` is inclusive everywhere.
- `delete_file` is `dangerous`; `untrash_email` is `standard`. Account modes apply as in the CLI.
- Every tool returns failures as `{"error": ...}` (some used to raise). `get_email(prefer_html=…)` is removed (use `body=`). `list_provider_slots` entries are `{name, mode, provider_class}`.

**Breaking — configuration and SDK**

| Removed | Use instead |
|---|---|
| `CREDENTIALS_DIR` | `IOBOX_HOME` (default `~/.iobox`) |
| `GOOGLE_APPLICATION_CREDENTIALS` | `IOBOX_GOOGLE_CLIENT_SECRETS` (default `$IOBOX_HOME/credentials.json`) — the old name is Google's variable for service-account keys |
| `IOBOX_ACCOUNT`, `IOBOX_PROVIDER`, `GMAIL_TOKEN_FILE` | accounts in a workspace (`iobox space add`) |

- `iobox.providers.get_provider` and `iobox.accounts` are removed; providers require `auth=` (`GmailProvider(auth)`, `OutlookCalendarProvider(auth, mode)`, …); `GoogleAuth`/`MicrosoftAuth` require an account. Use `iobox.workspace.load_workspace()` / `Workspace.from_config()`.
- Removed legacy auth helpers: `get_gmail_service`, `check_auth_status`, `get_gmail_profile`, `get_outlook_account`, `check_outlook_auth_status`, the `token.json` migration and `modes.SCOPES_BY_MODE`.
- `download_email_attachments(email_data, output_dir, download_fn, …)` requires `download_fn`.
- Library modules no longer call `load_dotenv()` on import; the CLI and MCP server load `.env` from the working directory.

**Moving from a 0.7 single-account setup**
1. Move `credentials.json` into `~/.iobox/` (or set `IOBOX_GOOGLE_CLIENT_SECRETS`).
2. `iobox space create personal` then `iobox space add google you@gmail.com --email [--calendar --drive]` (signs in again; old `tokens/default/` files aren't reused).
3. Replace commands and env vars using the tables above.

**New — Gmail filters, label polling, sign-in over SSH**
- **Gmail filters.** `iobox email filters preview|list|create|delete` and MCP `preview_filter`, `list_filters` (readonly), `create_filter`, `delete_filter` (standard). `preview` summarises recent matches by sender from headers only. `create` reuses an identical existing filter, and `--apply-existing` / `apply_to_existing=True` also labels current matches from the last `days` days. SDK: `FilterCriteria`, `FilterAction`, `EmailProvider.preview_filter/list_filters/create_filter/delete_filter` (Outlook: not supported).
- **New scope for standard Google accounts: `gmail.settings.basic`.** It is requested at sign-in but not required to use a saved token, so existing sign-ins keep working. Only filter create/delete need it, and they stop with *"Re-consent needed for filters"* (`MissingScopeError`) until you run `iobox space login ACCOUNT` once. `space login` now asks for any scope the saved token lacks, keeping the ones already granted.
- **Poll by label, including labels added later (upstream issue 5).** `GmailProvider.get_new_messages[_with_token](token, history_types=[...], label=NAME)` supports `"labelAdded"`, so mail labelled by hand or by a later filter run is reported; `get_new_messages_with_token` takes the new token from the history response. New `iobox email poll` and MCP `poll_emails` (readonly).
- **Sign in from a headless machine.** `space add` / `space login` take `--no-browser` (print the URL, paste back the redirect; Microsoft uses a device code) and `--port N` (fixed redirect port plus the `ssh -L` line to forward it). `--no-browser` is the default inside an SSH session. Google sign-ins send `prompt=consent`, so every sign-in returns a refresh token.
- `space login` / `logout` / `mode` / `remove` accept the account email as well as the number, id or slot.
- `space add o365 ACCOUNT --drive` adds OneDrive (it used to be refused).

**Fixes**
- Outlook calendar listing left out the `--before` day; a date-only `before` is now inclusive, as on Google.
- Fresh installs crashed on import: the CLI now uses Typer's own API (Typer 0.29 bundles its own Click; `typer>=0.29` is required) and `mcp` is pinned below 2 (2.x renamed `FastMCP`). With Typer 0.29 a usage error could also hide the access-mode error for `--help` on a blocked command.
- A rotated Google client secret no longer destroys saved tokens: refresh uses the secret from the current client file, and a rejected client keeps the token with a clear error.
- Running a command could open several browser sign-ins at once (one per account) and save a token under the wrong account name.
- `email draft list` crashed on Gmail (draft summaries lacked `message_id`).
- Batch untrash on Outlook matched messages in every folder and moved them all to the Inbox; `EmailQuery.in_trash` now limits it to Deleted Items (Gmail: `in:trash`).
- `email save --thread` / `email get` print provider errors instead of a traceback; `events list` / `files list` print item IDs; `email search --verbose` prints thread IDs.
- Tests never touch the real `~/.iobox` (an autouse fixture isolates `HOME`; a session check fails the run otherwise).

## 0.7.0

The hardening release. A full code review (six parallel reviewers, ~75 findings plus follow-ups) and fixes across every layer — security, data correctness, sync, workspaces, and a rewrite of the Microsoft 365 providers against the real python-o365 API. The docs site was reorganised into Get Started / MCP / CLI / SDK / Reference. The issue register is in `.dev/issues.md`.

**Breaking / behaviour changes**
- **Sending mail always needs `dangerous` mode.** `draft-send` (CLI) and `send_gmail_draft` (MCP) moved from `standard` to `dangerous`.
- **MCP file access is confined** to `IOBOX_MCP_ROOT` (default `~/iobox`). Every `output_dir`, `output_path`, `attachments` and `local_path` must resolve inside it; `~/.iobox` is always refused; downloads never overwrite.
- **CLI `--mode` gates `events`/`files` subcommands** like the MCP server (`events delete` → `dangerous`; create/rsvp/upload/mkdir/delete → `standard`).
- **Gmail write methods return `{"message_id", "status", ...}`** (draft id for drafts) instead of raw API dicts.
- **Microsoft 365 tokens are per tier**: `~/.iobox/tokens/<account>/microsoft_token_{readonly|standard}.txt`. Legacy files migrate to `standard`; readonly sessions re-consent with read-only scopes.
- **`save --sync` / `save_emails_by_query(sync=True)`** re-run the query from the day before the last complete run and skip saved IDs (previously: every new mailbox message, ignoring the query). Changing the query starts a full sync.
- **Email `--end-date` is inclusive**; calendar date-only `before` is inclusive and interpreted in local time.
- **Fan-out results carry `slot`**; failed slots are reported (`Workspace.last_errors`, MCP `{"slot", "error"}` entries, CLI warnings); unknown `--provider`/`provider` slots are errors; `max_results` caps the merged total.
- **MCP batch tools** require a non-empty query and `days >= 1`, cap `max_results` at 100, and report per-item `succeeded`/`failed`.
- **A misspelled or broken workspace is an error** in MCP instead of silently using legacy single-account Gmail.
- **Removed:** `Workspace.auth_status()`, `_check_write_mode()`, `WorkspaceSession`; MCP `save_email(include_spam_trash)` and `save_thread(prefer_html, include_spam_trash)`; `check_auth` no longer returns live mailbox counts.
- **Email frontmatter** is emitted with `yaml.safe_dump` (values may now be quoted).

**Security**
- Token files written 0600 (dirs 0700), atomically; workspace names and account strings validated before use in paths.
- The MCP server never starts an interactive OAuth flow (`iobox.auth_policy`).
- Drive query values fully escaped; attachment paths and filenames sanitised and contained.

**Correctness**
- Email frontmatter is valid YAML for any subject (`Re: …` previously broke parsers).
- Results sorted by parsed dates (were sorted as text); cross-type search sorts events by start, files by modified time.
- Gmail: per-account label cache with refresh; bodies decoded by charset; multipart bodies joined; non-ASCII headers/filenames encoded correctly; HTML mail gets a real text/plain alternative; scope coverage checked on cached tokens; revoked refresh tokens recovered.
- Google Calendar: local-time bounds, no hard-coded UTC on create, `update_event` field mapping, paged sync tokens.
- Microsoft 365: rewritten against python-o365 2.1.9 — ImmutableId on every request, real query builder and KQL `$search`, correct calendar/RSVP/OneDrive APIs, requested scopes actually honoured, attachments downloaded, delta 410 handling, `$batch` per-item errors and 429 retries, large-attachment upload sessions, Deleted Items/Junk excluded unless asked.
- Filenames use the message date; unique, id-suffixed event/file exports; duplicate detection reads frontmatter `message_id`.
- Slugs are unique per space; config file name is authoritative; malformed configs give clean errors; atomic config writes.
- Embedding index records backend/model/dimensions and refuses mismatches; local backend fixed; consistent cosine scores. (Building an index from the CLI/MCP is not yet available — see `.dev/specs/indexed-search.md`.)
- No more `logging.basicConfig` at import.

**Developer**
- O365 tests drive the real python-o365 classes with a fake Graph HTTP layer; O365 and MCP are dev dependencies and installed in CI.
- pytest live logging disabled (it closed click's CliRunner output in CLI tests).

---

## 0.6.0

The pluggable-storage release. iobox's OAuth tokens are no longer hard-coded
to live as JSON files on disk — embedders can inject any backend that
implements the new `TokenStore` protocol. The CLI is unchanged; the default
is the same on-disk layout as 0.5.0.

**TokenStore protocol**
- New `iobox.providers.token_store.TokenStore` Protocol with `load` / `save` / `delete`.
- New `FilesystemTokenStore(credentials_dir)` — preserves the historical
  `<credentials_dir>/tokens/<account>/token_<tier>.json` layout. Default for
  `GoogleAuth` and `MicrosoftAuth`.
- `GoogleAuth.__init__` accepts an optional `token_store` argument; when
  omitted, falls back to `FilesystemTokenStore(credentials_dir)`.
- `MicrosoftAuth.__init__` accepts an optional `token_store`; when set,
  routes O365's token cache through a `TokenStoreTokenBackend` adapter
  (BaseTokenBackend → TokenStore). When omitted, falls back to O365's
  built-in `FileSystemTokenBackend` so existing on-disk tokens keep
  working.
- Server embedders (e.g. Nexus) implement `PostgresTokenStore` to scope
  tokens per authenticated user with at-rest encryption.

**Compatibility**
- Existing on-disk tokens load unchanged.
- `GMAIL_TOKEN_FILE` legacy override still applies for the default
  filesystem store; custom stores see all reads/writes flow through them.

---

## 0.5.0

The workspace release. iobox is no longer a single-provider tool — it's a multi-account, multi-service workspace that fans out queries across everything you've configured.

**Workspace layer**
- `Workspace` compositor fans out search across all registered provider slots simultaneously; per-slot failures are caught and logged, never fatal
- Named spaces configured in `~/.iobox/workspaces/NAME.toml`; `iobox space` command group to create, add, list, use, login, logout, and remove service sessions
- `WorkspaceSession` and `ProviderSlot` model the active configuration at runtime

**Calendar providers**
- `GoogleCalendarProvider` — list, get, create, update, delete, RSVP
- `OutlookCalendarProvider` — list, get, create, update, delete, RSVP
- `iobox events` CLI command group

**File providers**
- `GoogleDriveProvider` — search, list, get, download, upload, delete, mkdir
- `OneDriveProvider` — search, list, get, download, upload, delete, mkdir
- `iobox files` CLI command group

**Processing layer**
- Unified `Resource → Markdown` converter for Email, Event, and File types
- `FileManager` — save resources to disk with deduplication and attachment handling
- AI summarization via Claude (`pip install 'iobox[ai]'`)
- Semantic search — embedding backends (OpenAI, Voyage, local) + `ResourceIndex` backed by sqlite-vec (`pip install 'iobox[semantic]'`)

**MCP server**
- All workspace tools exposed via FastMCP; workspace-aware context
- `iobox-mcp` CLI entry point for Claude Desktop integration

---

## 0.4.0

Provider abstraction and Microsoft 365 email support.

- Introduced `EmailProvider`, `CalendarProvider`, and `FileProvider` ABCs in `providers/base.py` with a shared `Resource` → `Email` / `Event` / `File` type hierarchy and `EmailQuery`, `EventQuery`, `FileQuery` dataclasses
- `OutlookProvider` — Microsoft 365 / Exchange Online email via the `O365` library; ImmutableId for stable message IDs across folder moves; inbox search, full read + write parity with Gmail
- `GoogleAuth` — per-account, per-scope-tier token storage with legacy `token.json` migration
- `MicrosoftAuth` — per-account MSAL token storage with legacy `o365_token.txt` migration
- `get_provider()` factory in `providers/__init__.py`
- Multi-account token namespacing via `IOBOX_ACCOUNT` / `--account` flag

---

## 0.3.0

MCP server and packaging.

- MCP server built on FastMCP — all Gmail operations exposed as tools for Claude Desktop, Cursor, and other MCP clients
- Full CLI parity in MCP: search, get, save, send, forward, draft management, label management, trash operations, auth check
- Batch MCP tools for forward and trash operations
- `pip install 'iobox[mcp]'` optional extra
- Replaced `setup.py` with `pyproject.toml` (hatchling); added optional extras for `outlook`, `mcp`, `ai`, `semantic`, `dev`
- GitHub Actions CI — lint (ruff), type-check (mypy), tests (pytest + coverage)
- GitHub Actions release workflow — trusted publishing to PyPI on `v*` tags

---

## 0.2.0

Full Gmail read + write surface.

- `send` — plain text and HTML email with attachments
- `forward` — forward a message with an optional note; batch forward by query
- `draft-create`, `draft-list`, `draft-send`, `draft-delete`
- `label` — add/remove labels, star, archive; batch label operations by query
- `trash` — move to trash / restore; batch trash by query
- Thread export — save an entire thread as a single Markdown file
- Batch message fetching via Gmail's `batchGet` API
- Incremental sync via Gmail history API (`--sync` flag on `save`)
- HTML email rendering — inline styles stripped, links and tables preserved
- Attachment sending from local file paths
- Search pagination fix for result sets larger than one page

---

## 0.1.0

Initial release.

- Gmail search with flexible query syntax and date filtering
- Email to Markdown conversion with YAML frontmatter
- HTML to Markdown conversion (links, tables, lists, formatting)
- Attachment downloads with type filtering
- Duplicate detection to avoid re-downloading emails
- CLI with `search`, `save`, `auth-status`, and `version` commands
