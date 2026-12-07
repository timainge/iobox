# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Strategic Direction

Iobox is a **personal workspace context tool** — a single interface for searching, retrieving, and exporting email messages, calendar events, and files across multiple accounts and providers.

Key design decisions:
- **Workspace** is the primary user-facing abstraction — not the provider. Users operate against a named workspace (e.g. "personal", "work") that fans out across multiple configured providers.
- **Three independent provider ABCs**: `EmailProvider`, `CalendarProvider`, `FileProvider` — never a monolithic one. Mix-and-match across ecosystems is a valid use case (Gmail + OneDrive).
- **Google-first ordering**: Gmail → Google Calendar → Google Drive → Outlook → O365 Calendar → OneDrive.

## Current State

All provider types and the workspace compositor are implemented and tested (Google providers via live tests; O365 providers via unit tests only — not yet tested against a real M365 tenant).

- Provider ABCs: `EmailProvider`, `CalendarProvider`, `FileProvider` — all with full read + write methods
- `GmailProvider`, `OutlookProvider` — email, read + write
- `GoogleCalendarProvider`, `OutlookCalendarProvider` — calendar, read + write
- `GoogleDriveProvider`, `OneDriveProvider` — files, read + write
- `Workspace` compositor — fans out cross-type search; resolves one account ("slot") for single-item operations; every CLI command and MCP tool goes through it (there is no single-account mode)
- `processing/` package — Markdown conversion, Claude summarization, semantic embedding + search
- Full MCP server with workspace-aware tools; CI/CD; PyPI packaging

## Version Policy

**Current version: `0.8.0`** — will remain below `1.0.0` until O365 providers (Outlook email, calendar, OneDrive) are tested end-to-end against a real Microsoft 365 tenant. Do not bump to `1.0.0` or above until live O365 testing passes.

Set up an M365 dev sandbox for O365 testing: see `.dev/testing-o365.md` for instructions.

## Provider Architecture

Iobox uses an abstract provider layer so multiple backends share a single CLI and MCP surface.

- **`EmailProvider` ABC** — `src/iobox/providers/base.py` defines the interface (search, retrieve, send, label, trash, sync, etc.).
- **`GmailProvider`** — Google Gmail API (`src/iobox/providers/google/email.py`). Default provider.
- **`OutlookProvider`** — Microsoft 365 / Exchange Online via the `O365` library (`src/iobox/providers/o365/email.py`).

### Accounts, slots and modes

Accounts are added to a workspace (`iobox space add google|o365 ACCOUNT --email --calendar --drive`); `Workspace.from_config` turns each into provider *slots* named after the account (`tim-gmail`, `tim-gmail-cal`, `tim-gmail-drive`). CLI `--provider SLOT` / MCP `provider=` picks one. Each account has a mode (`readonly|standard|dangerous`) that sets its OAuth scopes and caps what may be done with it; the global `--mode`/`IOBOX_MODE` is a second ceiling.

### Outlook setup

```bash
pip install 'iobox[outlook]'
```

Required env vars:
```
OUTLOOK_CLIENT_ID=<your Azure app client ID>
OUTLOOK_TENANT_ID=<your tenant ID or "common">
```

## Architecture

### Provider layer (primary abstraction)

```
src/iobox/providers/
  base.py                # Provider ABCs: EmailProvider, CalendarProvider, FileProvider
                         # Type hierarchy: Resource, Email, Event, File, AttendeeInfo
                         # Query types: EmailQuery, EventQuery, FileQuery
  __init__.py            # type + ABC re-exports (no factory: Workspace.from_config builds providers)
  token_store.py         # TokenStore protocol + FilesystemTokenStore (Google tokens); private-file helpers

  google/
    __init__.py
    auth.py              # GoogleAuth — one token per (account, scope-tier)
    email.py             # GmailProvider
    calendar.py          # GoogleCalendarProvider
    files.py             # GoogleDriveProvider
    _retrieval.py        # Gmail message retrieval and attachment download
    _search.py           # Gmail API search and query parsing
    _sender.py           # Gmail compose, send, forward, draft management
    _filters.py          # Gmail filters: preview (headers only), list, create (idempotent, backfill), delete

  o365/
    __init__.py
    auth.py              # MicrosoftAuth — one token per (account, tier); migrates pre-tier tokens
    email.py             # OutlookProvider — Microsoft Graph via O365 library; ImmutableId
    calendar.py          # OutlookCalendarProvider
    files.py             # OneDriveProvider
```

### Workspace layer

- **`src/iobox/workspace.py`**: `Workspace` compositor — fan-out (`search_emails`, `search_trash`, `list_events`, `list_files`, `search`), slot resolution (`slot(kind, name)` refuses to guess between several), `ProviderSlot` (with `mode`, `require_mode()`), `load_workspace()`, typed errors (`NoWorkspaceError`, `WorkspaceLoadError`, `SlotError`, `SlotModeError`), and the shared email actions `apply_label_actions()` / `run_batch()`
- **`src/iobox/space_config.py`**: Space config schema, I/O and paths — `IOBOX_HOME` (env override), `google_client_secrets_file()`, `token_file_for()`/`token_files_for()`, `SpaceConfig`, `ServiceEntry`; `load_space()`, `save_space()`, `list_spaces()`, `get_active_space()`, `set_active_space()`. Space configs live at `$IOBOX_HOME/workspaces/NAME.toml`.

### Processing modules

- **`src/iobox/processing/markdown.py`**: Unified resource→Markdown converter for Event, File, and Email types (`convert_resource_to_markdown`, `convert_event_to_markdown`, `convert_file_to_markdown`, `convert_message_to_markdown`)
- **`src/iobox/processing/markdown_converter.py`**: Email-specific Markdown conversion — HTML→Markdown, YAML frontmatter, thread formatting (`convert_email_to_markdown`, `convert_thread_to_markdown`)
- **`src/iobox/processing/file_manager.py`**: Save resources to disk, dedup, attachment handling, `SyncState`
- **`src/iobox/processing/batch_save.py`**: `save_emails_matching()` — query → save across slots with dedup and sync; shared by `iobox email save -q` and MCP `save_emails_by_query`
- **`src/iobox/processing/summarize.py`**: Claude-powered resource summarization (`pip install 'iobox[ai]'`)
- **`src/iobox/processing/embed.py`**: Embedding backends (OpenAI, Voyage, local) + `ResourceIndex` (sqlite-vec) + `embed_resources()` + `semantic_search()` (`pip install 'iobox[semantic]'`)

### Shared modules

- **`src/iobox/cli/`**: Typer CLI package — `__init__.py` (root app, global `--space/--mode`, `version`, cross-type `search`), `_common.py` (mode gating, workspace/slot resolution, shared options), `_space.py`, `_email.py`, `_events.py`, `_files.py`
- **`src/iobox/__main__.py`**: Package entry point — `python -m iobox` delegates to `cli.app()`
- **`src/iobox/modes.py`**: Access modes; CLI command and MCP tool tiers (`CLI_COMMANDS_BY_MODE`, `MCP_TOOLS_BY_MODE`); `required_mode()`, `mode_allows()`, `tier_for_mode()`, `get_google_scopes()` (`get_microsoft_scopes()` lives in `providers/o365/auth.py`)
- **`src/iobox/auth_policy.py`**: Whether this process may open a browser for sign-in (only `space add`/`space login` may), and how (`ConsentOptions`: `--no-browser` paste-back / device code, `--port` for an SSH tunnel; SSH sessions default to no-browser)
- **`src/iobox/utils.py`**: Filenames, slugs, date parsing (`parse_date_range`, `parse_ymd`)
- **`src/iobox/mcp_server/`**: FastMCP server package — `_core.py` (registry, error wrapping, workspace/slot resolution), `_paths.py` (`IOBOX_MCP_ROOT` confinement), `_email_tools.py`, `_calendar_files_tools.py`, `_workspace_tools.py`

### Key Dependencies

- **Google APIs**: `google-api-python-client`, `google-auth-httplib2`, `google-auth-oauthlib`
- **Microsoft**: `O365` (optional, bundles MSAL) — `pip install 'iobox[outlook]'`
- **CLI**: `typer`
- **Content**: `html2text`, `PyYAML`
- **MCP**: `mcp` (optional) — `pip install 'iobox[mcp]'`
- **Config**: `python-dotenv`, `tomli-w` (space configs are TOML)

## Development Commands

```bash
# Full pre-commit check (lint + type-check + tests)
make check

make lint        # ruff linting
make fmt         # ruff formatting
make type-check  # mypy type checking
make test        # unit + integration tests

# Testing
uv run pytest                          # all tests with coverage
uv run pytest tests/unit
uv run pytest tests/integration
uv run pytest tests/unit/test_google_auth.py

# Install
uv sync
pip install -e .
```

## Authentication

All state lives under `IOBOX_HOME` (default `~/.iobox`). Only `iobox space add` and `iobox space login` run an interactive sign-in, and they check that the account that signed in is the one requested. Every other CLI command and the MCP server use saved tokens and report "run `iobox space login`" when one is missing or rejected.

### Google

1. Create a Google Cloud project with the Gmail, Calendar and Drive APIs enabled
2. Download a *Desktop app* OAuth client as `$IOBOX_HOME/credentials.json` (or set `IOBOX_GOOGLE_CLIENT_SECRETS`)
3. `iobox space add google ACCOUNT --email ...` signs in

Tokens: `$IOBOX_HOME/tokens/{account}/token_{readonly|standard}.json` (dangerous reuses standard). A readonly session accepts a broader standard token. `GoogleAuth` refreshes with the client secret from the current client file when it is for the same client, and keeps the token (raising a clear error) if Google rejects the client itself.

### Microsoft 365 / Outlook

Set `OUTLOOK_CLIENT_ID` and optionally `OUTLOOK_TENANT_ID` (defaults to `"common"`). Tokens: `$IOBOX_HOME/tokens/{account}/microsoft_token_{readonly|standard}.txt` (one per tier; a readonly session never reuses a write token). Pre-tier `microsoft_token.txt` / `o365_token.txt` files migrate to the standard tier on first use.

## Key Invariants

Knowing these prevents subtle bugs when working across providers or converters:

- **`EmailData["from_"]` vs `"from"`** — Providers store the sender under `from_` (underscore) to avoid the Python keyword `from`. However `markdown_converter.py` and `file_manager.py` expect `from` (no underscore). `processing.markdown_converter.email_data_to_dict()` bridges this — do not change the key in `EmailData` or provider return values.
- **Outlook and Gmail both search all mail** — `OutlookProvider` queries `/me/messages` (every folder). Like Gmail, Deleted Items and Junk are excluded unless `include_spam_trash=True`.
- **Outlook message IDs use ImmutableId** — Stable across folder moves. Set via `Prefer: IdType="ImmutableId"` header on all Graph requests.
- **Write ops return `{"message_id": ..., "status": ...}` — not `"id"`** — All provider write methods return a dict with `message_id` as the ID key. CLI code must read `result.get("message_id", ...)`.
- **Access modes gate subcommands and accounts** — `modes.py` lists qualified CLI names (`"email draft send"`, `"events delete"`) and MCP tool names per mode; the same tables give the mode an account (slot) needs. Anything that sends mail or deletes (`email send/forward/trash`, `email draft send`, `send_draft`, `delete_file` …) is `dangerous`. Add new write commands/tools to the right set — `test_every_tool_is_in_a_mode_table_and_vice_versa` enforces it for MCP.
- **Optional scopes** — `modes.OPTIONAL_SCOPES` (`gmail.settings.basic`) are requested at sign-in but not required to load a saved token, so adding a scope never breaks existing sign-ins. Operations needing one check `GoogleAuth.has_scope()` and raise `MissingScopeError` ("run `iobox space login ACCOUNT`"); `space login` passes `optional_scopes=()` so it re-consents for them.
- **Never guess an account** — single-item operations go through `Workspace.slot()`, which errors when several slots match; batch operations act through each result's `"slot"` (`run_batch`).
- **Partial failure in Workspace fan-out must not propagate as exceptions** — `Workspace.search()` and `list_events()`/`list_files()` catch per-slot exceptions, log them, and continue. Never let one provider bring down the whole query.

## Configuration

Environment variables (`.env` in the working directory, or shell):

| Variable | Default | Purpose |
|---|---|---|
| `IOBOX_HOME` | `~/.iobox` | Workspaces, tokens, indexes, Google client file |
| `IOBOX_GOOGLE_CLIENT_SECRETS` | `$IOBOX_HOME/credentials.json` | Google OAuth client file |
| `IOBOX_MODE` | `standard` | Highest access mode: `readonly`, `standard`, `dangerous` |
| `OUTLOOK_CLIENT_ID` | — | Azure app client ID (required for Outlook) |
| `OUTLOOK_CLIENT_SECRET` | — | Azure client secret (optional) |
| `OUTLOOK_TENANT_ID` | `common` | Azure tenant ID |
| `IOBOX_MCP_ROOT` | `~/iobox` | Only directory MCP tools may read from or write to (`IOBOX_HOME` is always refused) |

For live testing against real accounts use a separate home, e.g. `IOBOX_HOME=~/kimchi.iobox`.

## CLI Commands

```bash
# Workspaces and accounts (always allowed)
iobox space create personal
iobox space add google you@gmail.com --email --calendar --drive --mode standard
iobox space add o365 corp@company.com --email --calendar --drive --read
iobox space list | status | use NAME
iobox space mode N|SLUG dangerous
iobox space login N|SLUG|EMAIL [--no-browser | --port 8765]   # with `space add`, the only commands that sign in
iobox space logout N|SLUG
iobox space remove N|SLUG

# Global options: --space/-w NAME, --mode readonly|standard|dangerous; --provider SLOT per command
iobox search "Q4 planning" --types email,event,file

# Email
iobox email search "from:newsletter@example.com" -n 20 -d 3 [--verbose]
iobox email get MESSAGE_ID
iobox email save MESSAGE_ID -o ./output
iobox email save -q "label:important" -n 50 -d 14 -o ./emails [--sync] [--attachments]
iobox email save --thread THREAD_ID -o ./output
iobox email send --to a@b.com -s "Hello" -b "Message"
iobox email forward MESSAGE_ID --to a@b.com
iobox email label MESSAGE_ID --star | -q QUERY --archive -y
iobox email trash MESSAGE_ID | untrash MESSAGE_ID
iobox email draft create|list|send DRAFT_ID|delete DRAFT_ID
iobox email poll [--since TOKEN] [--label gn/ingest --label-added]
iobox email filters preview --from "@x.org OR @y.com" -d 90
iobox email filters create --from "@x.org" --label gn/ingest --skip-inbox --apply-existing
iobox email filters list | delete FILTER_ID

# Calendar
iobox events list --after 2026-01-01 --before 2026-03-31 [-q TEXT]
iobox events get|save|delete EVENT_ID
iobox events create --title "Standup" --start "2026-04-01T09:00" --end "2026-04-01T09:30"
iobox events rsvp EVENT_ID --response accepted

# Files
iobox files list "Q4 report" --provider you-gmail-drive
iobox files get|save|delete FILE_ID
iobox files upload ./report.pdf --parent-id FOLDER_ID
iobox files mkdir "New Folder"

iobox version
```

## Testing Strategy

- **Unit tests**: Mock provider/API responses with `pytest-mock` (`tests/unit/`)
- **Integration tests**: End-to-end workflow testing (`tests/integration/`)
- **Live tests**: CLI scenarios against one real email account of a workspace (`tests/live/`)
- **Isolation**: `tests/conftest.py` points `HOME` and every `IOBOX_HOME` path at a temp dir for each test and fails the run if the real `~/.iobox` changes
- **Coverage**: HTML reports in `htmlcov/` via `pyproject.toml` config
- **Fixtures**: Centralized mock responses in `tests/fixtures/` (`mock_responses.py`, `mock_outlook_responses.py`, `mock_calendar_responses.py`, `mock_drive_responses.py`)
- **Test grouping**: Prefer `class Test<Feature>` within test files — see `tests/unit/test_outlook_provider.py` as the canonical style

```bash
# Live tests (the slot must be signed in; sending needs it in dangerous mode)
IOBOX_HOME=~/kimchi.iobox IOBOX_LIVE_SLOT=tim.ainge-gmail python tests/live/run_tests.py [--read-only]
IOBOX_HOME=~/kimchi.iobox IOBOX_LIVE_SLOT=tim.ainge-gmail python tests/live/cleanup.py
```

For Outlook live testing guidance (what mocks can't verify, M365 dev sandbox setup): see the Version Policy section above and set up an M365 dev sandbox.

## File Output Format

Emails saved as markdown files with:
- YAML frontmatter: `message_id`, `thread_id`, `subject`, `from`, `to`, `cc`/`reply_to` (when present), `date`, `labels`, `saved_date`, `attachments` (`[]` when none)
- Markdown-converted body
- Attachments in `<output_dir>/attachments/{message_id}/` subdirectories

The MCP `save_email` tool returns a manifest — `{markdown_path, attachments: [{filename, path, inline, mime_type, size}]}` — so callers don't have to walk the tree. Inline parts (signature logos, `cid:` images) are flagged `inline=True` on `AttachmentInfo` and **skipped by default** when downloading; pass `include_inline=True` to keep them.
