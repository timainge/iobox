# Concepts

Five ideas explain how iobox works. Everything in the MCP, CLI, and SDK docs builds on them.

```mermaid
flowchart LR
    Q["One query"] --> W["Workspace: personal"]
    W --> S1["you-gmail (Gmail)"]
    W --> S2["you-gmail-cal (Google Calendar)"]
    W --> S3["you-gmail-drive (Google Drive)"]
    W --> S4["corp-company (Outlook)"]
    S1 & S2 & S3 & S4 --> R["Merged resources → data or Markdown"]
```

## Workspace

A **workspace** (also called a *space*) is a named collection of accounts — for example `personal` or `work`. It's the thing you point queries at, rather than at an individual provider.

- Workspaces are stored as TOML files at `~/.iobox/workspaces/NAME.toml`.
- One workspace is **active** at a time (recorded in `~/.iobox/active_space`). Commands and tools use it unless you name another.
- The first workspace you create becomes active automatically.

## Service session

A **service session** is one account added to a workspace: a service (`google` or `o365`), an account email, the scopes you've enabled, and a mode.

```toml
[workspace]
name = "personal"

[[services]]
number = 1
id = "google-yougmailcom"
slug = "you-gmail"
service = "google"
account = "you@gmail.com"
scopes = ["email", "calendar", "drive"]
mode = "readonly"
```

Each service session is signed in once, in your browser, when you add it (`iobox space add`), and again only if you run `iobox space login`. Nothing else opens a browser. Tokens are stored per account under `~/.iobox/tokens/ACCOUNT/` and are shared by every service enabled for that account.

| Scope | Google | Microsoft 365 |
|---|---|---|
| `email` | Gmail | Outlook |
| `calendar` | Google Calendar | Outlook Calendar |
| `drive` | Google Drive | OneDrive *(not yet available via `space add`)* |

## Slot

When a workspace loads, each enabled scope of each service session becomes a **provider slot**: a named provider instance. Slot names are derived from the account's *slug* (local part + first part of the domain):

| Account | Email slot | Calendar slot | Files slot |
|---|---|---|---|
| `you@gmail.com` | `you-gmail` | `you-gmail-cal` | `you-gmail-drive` |
| `corp@company.com` | `corp-company` | `corp-company-cal` | `corp-company-drive` |

Searches and lists **fan out** across every slot of the relevant type by default. Pass a slot name (`--provider` in the CLI, `provider=` in MCP tools, `providers=[…]` / `ws.slot(kind, name)` in the SDK) to target one account.

Operations on a single item — fetch by ID, send, create, delete — need exactly one slot. With one account of that type it is used automatically; with several, iobox stops and lists the slot names, and you pass the one you want. Every result carries the `slot` it came from, so you can pass it straight back.

## Resource

Everything iobox returns is a **resource**: an email, an event, or a file. Resources from different providers share a common shape — `id`, `provider_id`, `resource_type`, `title`, `created_at`, `modified_at`, `url` — plus type-specific fields like `start`/`end` for events or `mime_type` for files. See [SDK types](../sdk/types.md) for the full definitions.

Any resource can be exported to Markdown with YAML frontmatter. See [Output format](../reference/output-format.md).

## Access modes

iobox has two layers of protection against unintended changes, and an operation runs only if **both** allow it.

**1. Account mode** — set when you add an account (`iobox space add … --mode readonly|standard|dangerous`, or `--read` for `readonly`) and changed later with `iobox space mode`. It decides the OAuth scopes requested and what may be done with that account. A `readonly` account holds a read-only token, so it *cannot* modify anything, whatever tool or command is used.

**2. Process mode** — set with `--mode` (CLI) or `IOBOX_MODE` (CLI and MCP). It is a ceiling on which commands and tools exist at all:

| Mode | Allows | Example operations |
|---|---|---|
| `readonly` | Search, read, and save to disk | search, get, save, list |
| `standard` *(default)* | Reversible writes | drafts, labels, untrash, Gmail filters, create/update events, RSVP, upload files, create folders |
| `dangerous` | Outbound and destructive actions | send, forward, send a draft, trash, delete events, delete files |

Modes are additive: `standard` includes everything in `readonly`, and `dangerous` includes everything in `standard`. Sending mail — including sending a draft — always needs `dangerous` on both layers: run with `--mode dangerous` (or `IOBOX_MODE=dangerous`) **and** give the account `dangerous` with `iobox space mode ACCOUNT dangerous`. `space` commands are allowed in every mode.

!!! tip
    For an AI assistant, start with `IOBOX_MODE=readonly` and add accounts with `--read`. Widen access deliberately once you trust the setup.

## Where things live

```
~/.iobox/                 # or $IOBOX_HOME
  active_space            # name of the active workspace
  credentials.json        # Google OAuth client (or $IOBOX_GOOGLE_CLIENT_SECRETS)
  workspaces/
    personal.toml
    work.toml
  tokens/
    you@gmail.com/
      token_readonly.json
      token_standard.json
    corp@company.com/
      microsoft_token_readonly.txt
```
