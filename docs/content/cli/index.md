# CLI

The `iobox` command searches, exports, and acts on your email, calendar, and files from the terminal. It's also how you set up workspaces and sign in to accounts for the [MCP server](../mcp/index.md) and [SDK](../sdk/index.md).

Every command works on a [workspace](../get-started/concepts.md#workspace): the active one, or the one named with `--space`.

## Command groups

| Group | Commands | Operates on |
|---|---|---|
| **Workspaces** | [`space`](space.md) `create` · `list` · `use` · `status` · `add` · `mode` · `login` · `logout` · `remove` | `~/.iobox/workspaces/` |
| **Email** | [`email`](email.md) `search` · `get` · `save` · `send` · `forward` · `label` · `trash` · `untrash` · `draft create/list/send/delete` · `poll` · `filters preview/list/create/delete` | Email accounts |
| **Calendar** | [`events`](events.md) `list` · `get` · `save` · `create` · `delete` · `rsvp` | Calendar accounts |
| **Files** | [`files`](files.md) `list` · `get` · `save` · `upload` · `delete` · `mkdir` | Drive accounts |
| **Everything** | [`search`](search.md) | Email, calendar, and files at once |
| **Utility** | `version` | |

## Global options

Global options go **before** the command name.

| Option | Short | Env var | Default | Description |
|---|---|---|---|---|
| `--space` | `-w` | | active workspace | Workspace to use |
| `--mode` | | `IOBOX_MODE` | `standard` | Highest access mode allowed: `readonly`, `standard`, `dangerous` |
| `--version` | `-v` | | | Print the version and exit |

```bash
iobox --space work email search "invoice"
iobox --mode readonly events list
```

The CLI loads a `.env` file from the current directory (or the nearest parent) on start-up, so `IOBOX_MODE`, `OUTLOOK_CLIENT_ID`, and the other [environment variables](../reference/configuration.md) can live there.

## Accounts and `--provider`

Each account in a workspace contributes one **slot** per enabled service. Slot names come from the account's slug:

| Account | Email slot | Calendar slot | Drive slot |
|---|---|---|---|
| `you@gmail.com` | `you-gmail` | `you-gmail-cal` | `you-gmail-drive` |
| `corp@company.com` | `corp-company` | `corp-company-cal` | — |

Run `iobox space status` to see the slugs in your workspace.

- **List and search commands** (`email search`, `email save -q`, `events list`, `files list`, `search`) fan out across every account of that kind. `--provider SLOT` restricts them to one.
- **Single-item commands** (`email get`, `email send`, `events create`, `files upload`, …) act on one account. With only one account of that kind they use it; with several they stop and list the choices, so pass `--provider`:

    ```text
    Error: Workspace 'personal' has several email accounts (you-gmail, work-gmail); choose one with provider/--provider.
    ```

- **Batch email commands** (`email forward/label/trash/untrash -q`) search every account (or the `--provider` one) and act on each message through the account it came from.

Results always show the slot they came from, so you can pass it straight back as `--provider`. If one account fails during a fan-out (expired token, network error), the others still return and the failure is printed as a warning.

## Access modes

Two settings decide whether a command may run, and **both** must allow it:

1. **The global `--mode`** (or `IOBOX_MODE`) is a ceiling on which commands exist for this run.
2. **Each account's mode**, set with `iobox space add --mode …` (or `--read`) and changed with [`iobox space mode`](space.md#mode), limits what may be done with that account.

Each command needs a minimum mode:

| Mode | Commands |
|---|---|
| `readonly` | `search`, `version`, `email search/get/save/poll`, `email draft list`, `email filters preview/list`, `events list/get/save`, `files list/get/save` |
| `standard` | + `email label`, `email untrash`, `email draft create/delete`, `email filters create/delete`, `events create/rsvp`, `files upload/mkdir` |
| `dangerous` | + `email send/forward/trash`, `email draft send`, `events delete`, `files delete` |

`space` commands are allowed in every mode. Modes are additive: `standard` includes everything in `readonly`, and `dangerous` everything in `standard`.

Sending mail needs `dangerous` on both levels:

```bash
iobox space mode you-gmail dangerous        # once, for the account
iobox --mode dangerous email send --to someone@example.com -s "Hi" -b "Hello"
```

A command blocked by the global mode names the mode that allows it:

```text
Error: Command 'events delete' is not allowed in 'standard' mode. Use --mode dangerous to enable it.
```

A command blocked by the account's mode says how to change it:

```text
Error: 'you-gmail' is a standard account, but `iobox email send` needs dangerous. Run `iobox space mode google-yougmailcom dangerous` to allow it.
```

See [access modes](../get-started/concepts.md#access-modes) for how account modes map to OAuth scopes.

## Option conventions

The same option means the same thing on every command:

| Option | Meaning |
|---|---|
| `-n`, `--max` | Maximum number of results |
| `-d`, `--days` | Days back to search (ignored when `--after` is given) |
| `--after` | Start date, `YYYY-MM-DD` or `YYYY/MM/DD` |
| `--before` | End date, `YYYY-MM-DD` or `YYYY/MM/DD`, **inclusive** |
| `-q`, `--query` | Search text: the batch form of `email save/forward/label/trash/untrash`, the text filter on `events list`, and a Gmail query as `email filters` criteria |
| `-o`, `--output` | Output directory (created if missing; default `.`) |
| `-y`, `--yes` | Skip the confirmation prompt on destructive and batch commands |
| `--provider` | Slot to use — see [above](#accounts-and-provider) |

IDs (message, draft, event, file) are positional arguments: `iobox email get MESSAGE_ID`, `iobox events delete EVENT_ID`.

## Signing in

Only [`iobox space add`](space.md#add) and [`iobox space login`](space.md#login) sign in — in a browser, or [over SSH](space.md#signing-in-over-ssh). Every other command uses saved tokens; if an account isn't signed in, or its token no longer works, the command fails with a message telling you to run `iobox space login`.

## Common recipes

```bash
# Export a newsletter archive, then keep it up to date
iobox email save -q "from:digest@example.com" -d 365 -n 500 -o ./newsletters
iobox email save -q "from:digest@example.com" --sync -o ./newsletters

# This week's events across every calendar
iobox events list --after 2026-11-02 --before 2026-11-08

# Save a calendar event as Markdown
iobox events save EVENT_ID -o ./meetings

# Find a document across all drives
iobox files list "lease agreement"

# Everything mentioning a project, across all accounts and types
iobox search "Henderson"

# Use another workspace for one command, or switch
iobox -w work email search "is:unread"
iobox space use work
```

Upgrading from 0.7? See [Migrating to 0.8](../reference/migrating-0.8.md).
