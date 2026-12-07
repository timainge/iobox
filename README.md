# Iobox

[![PyPI](https://img.shields.io/pypi/v/iobox)](https://pypi.org/project/iobox/)
[![Python](https://img.shields.io/pypi/pyversions/iobox)](https://pypi.org/project/iobox/)
[![CI](https://github.com/timainge/iobox/actions/workflows/ci.yml/badge.svg)](https://github.com/timainge/iobox/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Docs](https://img.shields.io/badge/docs-timainge.github.io%2Fiobox-blue)](https://timainge.github.io/iobox/)

Your email is in one place. Your calendar is in another. Your files are somewhere else entirely.

**Iobox puts them in the same box.** One workspace fans out a single query across every account and service simultaneously — email, calendar events, and files — and returns clean Markdown. Use it from the CLI or wire it into Claude Desktop via MCP so your AI assistant can search your inbox directly.

> **Status (v0.8.0):** Google providers (Gmail, Calendar, Drive) are live-tested. Microsoft 365 providers (Outlook, Calendar, OneDrive) are implemented and verified against the real python-o365 library, but not yet tested against a real tenant — expect rough edges and please open issues.

## Why

Email inboxes, calendars, and file drives are full of valuable content but it's trapped in silos. Iobox unifies them under a single interface: search across all three resource types at once, save results as structured Markdown files, and expose everything to AI assistants via an MCP server.

## What's implemented

Iobox covers the full read + write surface for email, calendar, and files across Google and Microsoft 365.

### Providers

| Provider | Type | Read | Write |
|---|---|---|---|
| `GmailProvider` | Email | search, list, get, attachments, sync | send, forward, draft, label, trash, filters |
| `OutlookProvider` | Email | search, list, get, attachments, sync | send, forward, draft, label, trash |
| `GoogleCalendarProvider` | Calendar | list, get | create, update, delete, RSVP |
| `OutlookCalendarProvider` | Calendar | list, get | create, update, delete, RSVP |
| `GoogleDriveProvider` | Files | search, list, get, download | upload, update, delete, mkdir |
| `OneDriveProvider` | Files | search, list, get, download | upload, update, delete, mkdir |

### Workspace layer

- **Named workspaces** — accounts live in `~/.iobox/workspaces/NAME.toml` (`IOBOX_HOME` moves the whole home)
- **Fan-out queries** — list and search commands query every account at once; each result says which account (slot) it came from, and a failing account is reported without stopping the rest
- **`iobox space`** command group — create, list, use, status, add, mode, login, logout, remove

### Processing layer

- **Markdown conversion** — any Email, Event, or File resource exports as structured Markdown with YAML frontmatter
- **File manager** — save resources to disk with deduplication and attachment handling
- **AI summarization** — Claude-powered summaries (`pip install 'iobox[ai]'`)
- **Semantic search** — embedding backends (OpenAI, Voyage, local) + sqlite-vec index (`pip install 'iobox[semantic]'`)

### Access modes

- **readonly** — search and retrieve only; no writes
- **standard** — adds drafts, labels, untrash, Gmail filters, calendar and file writes
- **dangerous** — adds sending mail (including drafts), forwarding, and deleting (trash, events, files)

Each account has its own mode, and the global `--mode` / `IOBOX_MODE` sets a ceiling: an operation runs only when both allow it.

### MCP server

Exposes all workspace tools to Claude Desktop and other MCP clients via FastMCP.

## Installation

```bash
pip install iobox
```

### Optional extras

```bash
pip install 'iobox[outlook]'   # Microsoft 365 / Outlook support
pip install 'iobox[mcp]'       # MCP server for Claude Desktop
pip install 'iobox[ai]'        # AI summarization via Claude
pip install 'iobox[semantic]'  # Semantic search (OpenAI embeddings + sqlite-vec)
```

### Install from source

```bash
git clone https://github.com/timainge/iobox.git
cd iobox
uv sync
```

## Quick Start

### Google setup

1. Create a Google Cloud project with the **Gmail**, **Google Calendar** and **Google Drive** APIs enabled.
2. Create an OAuth client of type *Desktop app*, download its JSON and save it as `~/.iobox/credentials.json` (or point `IOBOX_GOOGLE_CLIENT_SECRETS` at it).
3. Create a workspace and add an account — a browser window opens for consent:

```bash
iobox space create personal
iobox space add google you@gmail.com --email --calendar --drive
iobox space status
```

Then search and save across every account in the workspace:

```bash
iobox email search "from:boss@example.com" -d 7
iobox email save -q "label:important" -n 50 -d 14 -o ./emails
iobox events list --after 2026-01-01
iobox files list "Q4 report"
iobox search "Q4 planning"            # email, events and files at once
```

### Outlook / Microsoft 365 setup

```bash
pip install 'iobox[outlook]'
export OUTLOOK_CLIENT_ID=<your Azure app client ID>
export OUTLOOK_TENANT_ID=<your tenant ID or "common">

iobox space add o365 you@company.com --email --calendar --read
```

### MCP server (Claude Desktop)

```bash
pip install 'iobox[mcp]'
```

Add to your Claude Desktop config (`~/Library/Application Support/Claude/claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "iobox": {
      "command": "iobox-mcp",
      "env": {
        "IOBOX_MODE": "readonly"
      }
    }
  }
}
```

The server uses the active workspace and never opens a browser: run `iobox space login N` in a terminal when an account needs signing in.

## CLI Reference

Global options: `--space/-w NAME` (default: the active workspace), `--mode readonly|standard|dangerous`.
When a workspace has several accounts of a kind, single-item commands need `--provider SLOT`
(slot names are listed by `iobox space status`; calendar slots end in `-cal`, drive slots in `-drive`).

### Email

```bash
iobox email search "from:newsletter@example.com" -d 3 [--provider SLOT] [--verbose]
iobox email get MESSAGE_ID
iobox email save MESSAGE_ID -o ./emails
iobox email save -q "label:important" -n 50 -d 14 -o ./emails [--sync] [--attachments]
iobox email save --thread THREAD_ID -o ./emails

iobox email send --to recipient@example.com -s "Hello" -b "Message"     # dangerous
iobox email forward MESSAGE_ID --to recipient@example.com               # dangerous
iobox email label MESSAGE_ID --star --mark-read                         # standard
iobox email label -q "from:x@y.com" --archive -y                        # batch
iobox email trash MESSAGE_ID                                            # dangerous
iobox email untrash MESSAGE_ID                                          # standard

iobox email draft create --to recipient@example.com -s "Subject" -b "Body"
iobox email draft list -n 10
iobox email draft send DRAFT_ID                                         # dangerous
iobox email draft delete DRAFT_ID
```

### Calendar

```bash
iobox events list --after 2026-01-01 --before 2026-04-01 [-q standup]
iobox events get EVENT_ID
iobox events save EVENT_ID -o ./events
iobox events create --title "Team meeting" --start "2026-04-01T10:00:00" \
    --end "2026-04-01T11:00:00" --attendee alice@company.com           # standard
iobox events rsvp EVENT_ID --response accepted                          # standard
iobox events delete EVENT_ID                                            # dangerous
```

### Files

```bash
iobox files list "Q4 report"
iobox files get FILE_ID
iobox files save FILE_ID -o ./files
iobox files upload ./report.pdf --name "Q4 Report.pdf"                  # standard
iobox files mkdir "Q4 Reports"                                          # standard
iobox files delete FILE_ID                                              # dangerous
```

### Workspaces and accounts

```bash
iobox space create NAME
iobox space list
iobox space use NAME
iobox space status

iobox space add google you@gmail.com --email --calendar --drive [--mode readonly|standard|dangerous]
iobox space add o365 you@company.com --email --calendar --read
iobox space mode 1 dangerous    # change what iobox may do with an account
iobox space login 1             # sign in again (number, id, slot name or email)
iobox space logout 1            # delete the saved token, keep the account
iobox space remove 1            # remove the account from the workspace
```

## Output Format

Emails saved as Markdown with YAML frontmatter:

```markdown
---
date: Mon, 23 Mar 2026 10:00:00 +1100
from: sender@example.com
labels:
- INBOX
message_id: 123456789abcdef
saved_date: '2026-03-24T21:30:00.123456'
subject: Your Newsletter Subject
thread_id: 123456789abcdef
to: recipient@example.com
---

# Your Newsletter Subject

[Email content in Markdown]
```

## Configuration

| Variable | Default | Description |
|---|---|---|
| `IOBOX_HOME` | `~/.iobox` | Where workspaces, tokens and indexes live |
| `IOBOX_GOOGLE_CLIENT_SECRETS` | `$IOBOX_HOME/credentials.json` | Google OAuth client file |
| `IOBOX_MODE` | `standard` | Highest access mode: `readonly`, `standard`, `dangerous` |
| `IOBOX_MCP_ROOT` | `~/iobox` | The only directory MCP tools may read from or write to |
| `OUTLOOK_CLIENT_ID` | — | Azure app client ID (required for Microsoft 365) |
| `OUTLOOK_CLIENT_SECRET` | — | Azure client secret (optional; without it the public-client flow is used) |
| `OUTLOOK_TENANT_ID` | `common` | Azure tenant ID |

A `.env` file in the working directory is loaded by the CLI and MCP server.

Upgrading from 0.7? See the [migration guide](https://timainge.github.io/iobox/reference/migrating-0.8/) — the single-account commands and `CREDENTIALS_DIR`/`IOBOX_ACCOUNT`/`IOBOX_PROVIDER` are gone.

## Development

```bash
uv sync
make check   # lint + type-check + tests
make test    # tests only
```

## Documentation

Full documentation: [timainge.github.io/iobox](https://timainge.github.io/iobox)

## License

MIT — see [LICENSE](LICENSE) for details.
