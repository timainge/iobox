# Tool Reference

Every tool below is registered only in the [access mode](configuration.md#access-modes) shown, and acts on an account only if that account's own mode allows it too. Full docstrings — which hosts surface to the model — are in `src/iobox/mcp_server/`.

**Common arguments.** Almost every tool also accepts:

- `workspace` — a workspace name. Defaults to the active workspace. With no workspace at all, every tool returns an error.
- `provider` — a [slot name](multi-account.md#targeting-one-account), as returned in each result's `slot` field and by `list_provider_slots`.

How `provider` is used depends on the tool:

| Kind of tool | Without `provider` | With `provider` |
|---|---|---|
| Search and list (`search_emails`, `list_events`, `list_files`, `save_emails_by_query`) | Fans out across every account of that kind | Only that account |
| Batch (`batch_modify_labels`, `batch_forward_emails`, `batch_trash_emails`) | Searches every email account, then acts on each message through the account it came from | Only that account |
| Single item (fetch by ID, send, create, delete, drafts, labels) | Uses the only account of that kind; **error** if there are several | That account |

When an assistant gets an error such as *"Workspace 'personal' has several email accounts (you-gmail, work-gmail); choose one with provider/--provider"*, it should retry with the `slot` from the search result it is acting on.

`search_workspace`, `semantic_search_workspace`, `auth_status`, `list_provider_slots`, and the workspace tools take no `provider`.

**File paths.** `output_dir`, `output_path`, `attachments`, and `local_path` are confined to the [file access root](configuration.md#file-access-root) (`IOBOX_MCP_ROOT`, default `~/iobox`). Relative paths resolve under it, and `output_dir="."` means the root itself. Downloads never overwrite an existing file.

**Dates.** `start_date` / `end_date` take `YYYY-MM-DD` (or `YYYY/MM/DD`); `after` / `before` take `YYYY-MM-DD` or an ISO 8601 datetime. `end_date` and a date-only `before` are inclusive.

## Cross-type

| Tool | Mode | Description | Key arguments |
|---|---|---|---|
| `search_workspace` | readonly | Search email, events, and files in parallel; results merged by date, each with `resource_type` and `slot` | `query`, `types=["email","event","file"]`, `max_results=10` (per type) |
| `semantic_search_workspace` | readonly | Vector search over the local embedding index (needs `iobox[semantic]` and a built index). Nothing in iobox builds the index yet, so on an unindexed workspace it returns `{"error": "No semantic index for workspace …"}` — use `search_workspace` instead | `query`, `types`, `top_k=10`, `backend="openai"` |

## Email

| Tool | Mode | Description | Key arguments |
|---|---|---|---|
| `search_emails` | readonly | Search email (Gmail syntax on Gmail; free text / basic operators on Outlook). Fans out across email accounts | `query`, `max_results=10`, `days=7`, `start_date`, `end_date`, `include_spam_trash` |
| `get_email` | readonly | Fetch one message with control over body size | `message_id`, `body="markdown"` (`none`/`text`/`html`/`markdown`), `max_body_chars` |
| `get_emails` | readonly | Fetch many messages from one account in one call — the fast path for triage. One entry per ID, in order; a message that can't be fetched is `{"message_id": ..., "error": ...}` in its place | `message_ids`, `body="none"`, `max_body_chars` |
| `save_email` | readonly | Save one message as Markdown; returns a manifest of written files | `message_id`, `output_dir="."`, `prefer_html=True`, `download_attachments`, `attachment_types`, `include_inline` |
| `save_thread` | readonly | Save a whole thread as one Markdown file; returns the file's path | `thread_id`, `output_dir="."` |
| `save_emails_by_query` | readonly | Search every account (or one) and save each match, skipping messages already saved in `output_dir`; `sync=True` re-runs the same query from the day before the last complete run. Returns `saved_count`, `skipped_count`, `attachment_count`, `failed` | `query`, `output_dir="."`, `max_results=10`, `days=7`, `start_date`, `end_date`, `prefer_html=True`, `download_attachments`, `attachment_types`, `include_inline`, `include_spam_trash`, `sync` |
| `download_email_attachment` | readonly | Download one attachment to disk or return it as base64 (`attachment_id` comes from `get_email`'s `attachments`) | `message_id`, `attachment_id`, `output_path` (required unless `return_base64`), `return_base64=False` |
| `list_drafts` | readonly | List drafts on one account | `max_results=10` |
| `list_labels` | readonly | List labels (Gmail) or categories (Outlook) on one account: `{"labels": {id: name}}` | — |
| `poll_emails` | readonly | Messages that changed on one account since a sync token; call without one to start. Gmail: `label` keeps messages with that label (by name), `label_added=True` (needs `label`) also reports mail that gained it later. Returns `sync_token` and `message_ids`; when the token is too old, `expired: true` and a fresh token — catch up with a search | `sync_token`, `label`, `label_added=False` |
| `preview_filter` | readonly | Test a Gmail filter: recent matches grouped by sender, with counts and sample subjects/dates (headers only, no bodies). Returns `query`, `days`, `total`, `truncated`, `senders`. Give at least one criterion | `from_addr`, `to_addr`, `subject`, `query`, `has_attachment`, `days=90` |
| `list_filters` | readonly | List Gmail filters on one account | — |
| `create_draft` | standard | Create a draft | `to`, `subject`, `body`, `cc`, `bcc`, `html`, `attachments` |
| `delete_draft` | standard | Delete a draft | `draft_id` |
| `create_label` | standard | Create a label, including nested (`Parent/Child`); an existing label is returned. Returns `id`, `name` | `name` |
| `modify_labels` | standard | Read/unread, star, archive, add/remove label on one message (`add_label` creates a missing label) | `message_id`, `mark_read`, `mark_unread`, `star`, `unstar`, `archive`, `add_label`, `remove_label` |
| `batch_modify_labels` | standard | Same actions for every message matching a query (see [batch limits](#batch-limits)) | `query`, `max_results=10`, `days=7`, `start_date`, `end_date`, …same flags |
| `untrash_email` | standard | Restore a message from the trash | `message_id` |
| `create_filter` | standard | Create a Gmail filter (an identical existing one is returned with `status: "exists"`). `apply_to_existing` also adds the label (only the label) to matches from the last `days` days. Returns `id`, `criteria`, `action`, `status`, and `applied_count` with `apply_to_existing`. Needs the gmail.settings.basic permission; older sign-ins get "re-consent needed" | criteria as `preview_filter`, `add_label`, `remove_inbox`, `mark_read`, `never_spam`, `apply_to_existing`, `days=90` |
| `delete_filter` | standard | Delete a Gmail filter (IDs from `list_filters`); labelled mail keeps its labels. Needs gmail.settings.basic, like `create_filter` | `filter_id` |
| `send_email` | dangerous | Send a new email | `to`, `subject`, `body`, `cc`, `bcc`, `html`, `attachments` |
| `send_draft` | dangerous | Send an existing draft | `draft_id` |
| `forward_email` | dangerous | Forward a message | `message_id`, `to`, `note` |
| `batch_forward_emails` | dangerous | Forward every message matching a query (see [batch limits](#batch-limits)) | `query`, `to`, `max_results=10`, `days=7`, `start_date`, `end_date`, `note` |
| `trash_email` | dangerous | Move a message to the trash | `message_id` |
| `batch_trash_emails` | dangerous | Trash every message matching a query (see [batch limits](#batch-limits)) | `query`, `max_results=10`, `days=7`, `start_date`, `end_date` |

Email tools work against whichever email provider the account uses (Gmail or Outlook). The filter tools and `poll_emails`' label options are Gmail only; on Outlook they return a "not supported" error.

### Batch limits

`batch_modify_labels`, `batch_forward_emails`, and `batch_trash_emails` refuse requests that could sweep the whole mailbox:

- `query` must be non-empty.
- `days` must be at least 1, unless an explicit `start_date` is given.
- `max_results` is capped at 100; a larger value is clamped and the result's `detail` says so.

They search every email account (or the `provider` one) and act on each message through the account it came from, checking that account's mode first. Each message is processed independently, so one failure doesn't stop the rest. The result reports what happened to every message:

```json
{"trashed_count": 2, "matched_count": 3, "succeeded": ["m1", "m3"], "failed": [{"message_id": "m2", "slot": "work-gmail", "error": "..."}]}
```

The count key is `modified_count`, `forwarded_count`, or `trashed_count` depending on the tool. When nothing matches, the counts are 0 and `detail` says so; when an account failed to search, `slot_errors` (slot → error) is added. `save_emails_by_query` likewise returns a `failed` list for messages it couldn't save, and `slot_errors` for accounts that failed to search.

!!! tip "Keeping responses small"
    A raw HTML email can be tens of thousands of characters. For triage, search first, then call `get_emails(message_ids=[…], body="none", provider=…)` to scan headers, and only fetch bodies (`body="markdown"`, `max_body_chars=4000`) for the messages that matter.

## Calendar

| Tool | Mode | Description | Key arguments |
|---|---|---|---|
| `list_events` | readonly | List events; fans out across calendars | `after`, `before` (YYYY-MM-DD, inclusive), `text`, `max_results=25` |
| `get_event` | readonly | Get one event | `event_id` |
| `save_event` | readonly | Save an event as Markdown; returns `filepath`, `title` | `event_id`, `output_dir="."` |
| `create_event` | standard | Create an event (ISO 8601 `start`/`end`, or `YYYY-MM-DD` for all-day); returns `id`, `title` | `title`, `start`, `end`, `description`, `location`, `attendees`, `all_day=False` |
| `update_event` | standard | Update fields on an event | `event_id`, `updates` (dict) |
| `rsvp_event` | standard | Respond to an invite | `event_id`, `response` (`accepted`/`declined`/`tentative`) |
| `delete_event` | dangerous | Delete an event | `event_id` |

## Files

| Tool | Mode | Description | Key arguments |
|---|---|---|---|
| `list_files` | readonly | Search files; fans out across drives | `query` (required), `max_results=20` |
| `get_file` | readonly | File metadata | `file_id` |
| `get_file_content` | readonly | Extracted text (Docs → text, Sheets → CSV, text files as-is) as `{"content": ...}` | `file_id` |
| `save_file` | readonly | Save metadata and extracted text as Markdown; returns `filepath`, `name` | `file_id`, `output_dir="."` |
| `download_file` | readonly | Download the binary to disk; returns `filepath`, `bytes_written` | `file_id`, `output_path` |
| `upload_file` | standard | Upload a local file; returns `id`, `name` | `local_path`, `name`, `parent_id` |
| `create_folder` | standard | Create a folder; returns `id`, `name` | `name`, `parent_id` |
| `delete_file` | dangerous | Trash a file, or delete permanently; `status` is `trashed` or `deleted_permanently` | `file_id`, `permanent=False` |

## Workspace and auth

| Tool | Mode | Description |
|---|---|---|
| `list_workspaces` | readonly | All workspaces and which is active (`{"workspaces": [...], "active": ...}`) |
| `list_provider_slots` | readonly | Every account in a workspace, by kind: `workspace`, plus `email`, `calendar`, `file` lists of `{name, mode, provider_class}` |
| `auth_status` | readonly | Sign-in state per account, plus the server's mode and what it allows (see below) |
| `set_active_workspace` | standard | Switch the active workspace (`name`); returns `{"active": name}` |

`auth_status(workspace=None, live=False)` returns `workspace`, `authenticated` (every account signed in), `services` (`{service, account, slot, mode, scopes, authenticated}` per account), and `mode` / `available_write_ops` / `available_send_ops` describing the server's `IOBOX_MODE` (plus a `mode_hint` when send tools aren't available). By default it only checks for saved tokens and never contacts Google or Microsoft. With `live=True` it also calls each signed-in slot to confirm the token works and which account it belongs to, adding `slots` (slot → `{authenticated, account, error}`). It never starts a sign-in.

## Return values

- Search and list tools return lists of dicts, each with a `slot` naming the account it came from. Email dicts use `from` (not `from_`) for the sender.
- When an account fails during a fan-out, the list ends with one `{"slot": ..., "error": ...}` entry per failed account; results from the other accounts are still returned.
- Email message and draft write tools (send, forward, drafts, `modify_labels`, trash/untrash) return a dict with `message_id` and `status`. Label and filter tools return `id` instead; `delete_event` returns `event_id` and `delete_file` `file_id`, each with `status`.
- Every failure — bad input, unknown or ambiguous `provider`, an account whose mode is too low, an account that isn't signed in, a provider error — comes back as `{"error": "..."}` (or `[{"error": "..."}]` for list tools) rather than being raised, so the assistant can see and react to it.
