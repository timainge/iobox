# Migrating to 0.8

iobox 0.8 is workspace-only. The legacy single-account setup — top-level email commands driven by `CREDENTIALS_DIR`, `IOBOX_ACCOUNT`, and `--provider gmail|outlook` — is gone. Every command, MCP tool, and SDK entry point now works on a [workspace](../get-started/concepts.md#workspace) stored in `~/.iobox` (or `$IOBOX_HOME`).

## Moving a working-directory setup

If you used iobox 0.7 with `credentials.json` and a `tokens/` directory in a working directory (or in `CREDENTIALS_DIR`):

1. Move the Google OAuth client into the iobox home:

    ```bash
    mkdir -p ~/.iobox
    mv /path/to/old/credentials.json ~/.iobox/credentials.json
    ```

    Or leave it where it is and set `IOBOX_GOOGLE_CLIENT_SECRETS=/path/to/old/credentials.json`.

2. Create a workspace and add each account you used, with the services you want:

    ```bash
    iobox space create personal
    iobox space add google you@gmail.com --email
    ```

    Add `--calendar` and `--drive` to use those services too. Each account can be added to a workspace once.

    `space add` signs in through your browser and saves a token under `~/.iobox/tokens/you@gmail.com/`. Pick the account's mode now (`--read`, or `--mode standard|dangerous`), or change it later with `iobox space mode`. To keep sending mail from the CLI, give the account `dangerous`:

    ```bash
    iobox space mode you-gmail dangerous
    ```

3. Check it:

    ```bash
    iobox space status
    iobox email search "is:unread"
    ```

4. Remove the old `tokens/` directory and unset `CREDENTIALS_DIR`, `IOBOX_ACCOUNT`, `IOBOX_PROVIDER`, `GMAIL_TOKEN_FILE`, and `GOOGLE_APPLICATION_CREDENTIALS` from your shell profile, `.env`, and MCP host config.

!!! tip "Reusing an old token"
    If your old tokens were in `tokens/you@gmail.com/` (that is, `IOBOX_ACCOUNT` was the email address), you can copy that directory to `~/.iobox/tokens/you@gmail.com/` before step 2. `space add` then reuses the token when it already has the scopes requested, and only checks that it belongs to the right account. Tokens under `tokens/default/` can't be reused — just sign in again.

Outlook users: keep `OUTLOOK_CLIENT_ID` / `OUTLOOK_TENANT_ID`, then `iobox space add o365 you@company.com --email`.

## CLI commands

| 0.7 | 0.8 |
|---|---|
| `iobox search -q QUERY` | `iobox email search QUERY` |
| `iobox save --message-id ID` | `iobox email save ID` |
| `iobox save --thread-id ID` | `iobox email save --thread ID` |
| `iobox save -q QUERY` | `iobox email save -q QUERY` |
| `iobox send …` | `iobox email send …` |
| `iobox forward --message-id ID --to …` | `iobox email forward ID --to …` |
| `iobox forward -q QUERY --to …` | `iobox email forward -q QUERY --to …` |
| `iobox label --message-id ID …` / `-q QUERY` | `iobox email label ID …` / `-q QUERY` |
| `iobox trash --message-id ID` | `iobox email trash ID` |
| `iobox trash --untrash …` | `iobox email untrash …` |
| `iobox draft-create …` | `iobox email draft create …` |
| `iobox draft-list` | `iobox email draft list` |
| `iobox draft-send --draft-id ID` | `iobox email draft send ID` |
| `iobox draft-delete --draft-id ID` | `iobox email draft delete ID` |
| `iobox auth-status` | `iobox space status` |
| `iobox workspace use NAME` | `iobox space use NAME` |
| `iobox workspace status -w NAME` | `iobox -w NAME space status` |
| `iobox events … --workspace NAME` | `iobox --space NAME events …` (global `-w`) |
| `iobox files list --query TEXT` | `iobox files list TEXT` |
| — | `iobox search QUERY` (new: email, events, and files at once) |
| — | `iobox space mode REF MODE` (new) |

### Options

| 0.7 | 0.8 |
|---|---|
| Global `--provider gmail\|outlook`, `--account NAME` | Removed. Accounts live in the workspace; pick one with `--provider SLOT` on the subcommand |
| `-m`, `--max-results` | `-n`, `--max` (everywhere) |
| `-s`, `--start-date` / `-e`, `--end-date` | `--after` / `--before` (`--before` is inclusive) |
| `--message-id`, `--draft-id` | Positional `MESSAGE_ID` / `DRAFT_ID` |
| `save --output-dir` | `email save --output` / `-o` |
| `save --download-attachments` | `email save --attachments` |
| `save --html-preferred` | Default; `--plain` prefers the plain-text part |
| `search -v` | `email search --verbose` (also shows the thread ID) |
| `events create -d` (description) | `events create --description` (no short form) |
| `files upload -n` (name) | `files upload --name` (no short form) |
| `label -q …` ran without asking | Asks first; `-y`/`--yes` skips it |

### Behaviour changes

- Email commands search **every** email account in the workspace; `--provider SLOT` narrows to one. Commands that act on one message, draft, event, or file use the only account of that kind, and stop with a list of slot names when there are several — they no longer silently use the first one.
- Each account now has a mode (`readonly`, `standard`, `dangerous`), and a command runs only if both the global `--mode` and the account's mode allow it. Accounts added with `--read` are `readonly`; others are `standard`. Sending, forwarding, trashing, and deleting need `dangerous`: run `iobox space mode REF dangerous`.
- `email untrash` is now `standard` (it was part of `dangerous` `trash`). `files delete` is now `dangerous` (was `standard`).
- Only `iobox space add` and `iobox space login` open a browser. Other commands fail with "run `iobox space login`" when a token is missing or invalid.
- `events list` and `files list` print each result's slot and id.

## MCP tools

| 0.7 | 0.8 |
|---|---|
| `search_gmail` | `search_emails` |
| `list_gmail_drafts` | `list_drafts` |
| `create_gmail_draft` | `create_draft` |
| `send_gmail_draft` | `send_draft` |
| `delete_gmail_draft` | `delete_draft` |
| `forward_gmail` | `forward_email` |
| `batch_forward_gmail` | `batch_forward_emails` |
| `trash_gmail` | `trash_email` |
| `untrash_gmail` (dangerous) | `untrash_email` (standard) |
| `batch_trash_gmail` | `batch_trash_emails` |
| `batch_modify_gmail_labels` | `batch_modify_labels` |
| `check_auth`, `workspace_auth_status` | `auth_status(workspace=None, live=False)` |
| `get_active_workspace` | `list_workspaces` (returns `active`) |
| `delete_file` (standard) | `delete_file` (dangerous) |
| `get_email(prefer_html=…)` | `get_email(body="html" \| "text" \| "markdown" \| "none")` |
| `list_provider_slots` entries `{name, tags, provider_class}` | `{name, mode, provider_class}` |

Other changes:

- **No workspace, no tools.** Without a workspace every tool returns `{"error": ...}`; the single-account Gmail fallback is gone.
- **`provider=` on single-item tools.** When the workspace has several accounts of a kind, tools that act on one item return an error listing the slots instead of using the first one. Pass the `slot` from the search result.
- **Batch tools fan out.** `batch_*` tools and `save_emails_by_query` search every email account (or the `provider` one) and act on each message through its own account. All batch tools accept `start_date` / `end_date`; `end_date` is inclusive.
- **Account modes are enforced.** A tool refuses to act on an account whose mode is lower than the tool's.
- **Errors.** Every tool reports failures as `{"error": ...}` (list tools: `[{"error": ...}]`), including sign-in problems, which say to run `iobox space login`.
- **Env vars.** Remove `CREDENTIALS_DIR`, `IOBOX_ACCOUNT`, and `GOOGLE_APPLICATION_CREDENTIALS` from the server's `env`.

Update any prompts, allowlists, or host permission settings that name the old tools.

## Environment variables

| 0.7 | 0.8 |
|---|---|
| `CREDENTIALS_DIR` | Removed. Everything lives in `~/.iobox`; set `IOBOX_HOME` to move it |
| `GOOGLE_APPLICATION_CREDENTIALS` | `IOBOX_GOOGLE_CLIENT_SECRETS` (default `$IOBOX_HOME/credentials.json`) |
| `IOBOX_ACCOUNT` | Removed. Add accounts with `iobox space add` |
| `IOBOX_PROVIDER` | Removed. Accounts are chosen with `--provider SLOT` / `provider=` |
| `GMAIL_TOKEN_FILE` | Removed. Tokens are always `~/.iobox/tokens/ACCOUNT/token_{tier}.json` |
| `IOBOX_MODE`, `IOBOX_MCP_ROOT`, `OUTLOOK_CLIENT_ID`, `OUTLOOK_CLIENT_SECRET`, `OUTLOOK_TENANT_ID` | Unchanged |
| — | `IOBOX_HOME` (new, default `~/.iobox`) |

## SDK

| 0.7 | 0.8 |
|---|---|
| `iobox.providers.get_provider(name)`, `iobox.accounts` | Removed. Build providers with an auth object, or use `load_workspace().slot(kind, name).provider` |
| `GmailProvider()` with default auth | `GmailProvider(auth=GoogleAuth(account=…, …))` — every provider needs `auth=`, and `GoogleAuth` / `MicrosoftAuth` need `account` |
| `OutlookCalendarProvider(account_email=…, credentials_dir=…, mode=…)` | `OutlookCalendarProvider(auth, mode)` |
| `OneDriveProvider(account_email=…, credentials_dir=…, mode=…)` | `OneDriveProvider(auth, mode)` |
| `Workspace.from_config(load_space(get_active_space()))` | `iobox.workspace.load_workspace()` (or `load_workspace(name)`); `Workspace.from_config(config)` still works |
| `ws.get_email_provider()` returned the first slot | Returns the only slot; raises `SlotError` when there are several and no name is given. New: `ws.slot(kind, name)` |
| `ProviderSlot(name, provider, tags)` | Adds `mode` (the account's access mode) and `require_mode(required, action)` |
| `ValueError` from workspace loading and slot lookup | `NoWorkspaceError`, `WorkspaceLoadError`, `SlotError`, `SlotModeError` — all `ValueError` subclasses |
| `download_email_attachments(service, email_data, output_dir, …)` | `download_email_attachments(email_data, output_dir, download_fn, attachment_filters=None, include_inline=False)` |

| `get_gmail_service`, `check_auth_status`, `get_gmail_profile`, `get_outlook_account`, `check_outlook_auth_status`, `modes.SCOPES_BY_MODE` | Removed, along with the `token.json` migration. Use `GoogleAuth` / `MicrosoftAuth` and `get_google_scopes()` / `get_microsoft_scopes()` |
| Importing iobox loaded `.env` | Library modules no longer call `load_dotenv()`; only the CLI and MCP server load `.env` from the working directory. Load it yourself in scripts that rely on it |

`GoogleAuth` and `MicrosoftAuth` default `credentials_dir` to the iobox home (`~/.iobox`), not the current directory. See [Workspace](../sdk/workspace.md) and [Providers](../sdk/providers.md).

## New Google scope for filters

0.8 adds Gmail filters (`iobox email filters …`, MCP `preview_filter` / `list_filters` / `create_filter` / `delete_filter`), and `standard`/`dangerous` Google accounts now also request `gmail.settings.basic`. Existing sign-ins keep working without it; only creating and deleting filters stop with *"Re-consent needed for filters"* until you run `iobox space login ACCOUNT` once.
