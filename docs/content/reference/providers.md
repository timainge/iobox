# Provider Behaviour

iobox normalises results across providers, but the underlying services differ. This page lists the differences that affect what you get back.

## Gmail

- **Searches all mail**, not just the inbox. Use `in:inbox` to narrow.
- **Query syntax** is native [Gmail search](https://support.google.com/mail/answer/7190) (`from:`, `has:attachment`, `newer_than:7d`, `label:`, …).
- **Labels** map to iobox tags. Nested labels use `/` (`Clients/Acme`).
- Rate-limited batch fetches are retried automatically.
- **Filters** (`email filters …`, SDK `preview_filter` / `list_filters` / `create_filter` / `delete_filter`) are Gmail-only. Creating and deleting need `gmail.settings.basic`; an account signed in before 0.8 gets *"Re-consent needed for filters"* (`MissingScopeError`) until `iobox space login ACCOUNT`.
- **Incremental sync** (`get_new_messages[_with_token]`) uses the History API from a `historyId`. It reports new mail by default; with `history_types=["messageAdded", "labelAdded"]` and `label=NAME` it also reports mail that gained the label later (`iobox email poll --label NAME --label-added`).

| Account mode | Scopes |
|---|---|
| `readonly` | `gmail.readonly` |
| `standard` / `dangerous` | `gmail.modify`, `gmail.compose`, `gmail.settings.basic` (optional — see filters above) |

## Google Calendar

- Events come from the **primary calendar** only.
- All-day events use a `date` (`2026-04-01`); timed events use an ISO datetime.
- `meeting_url` is taken from the Google Meet link or the conference entry points.
- Incremental sync is available in the SDK via `get_sync_state()` / `get_new_events(token)`.

| Account mode | Scope |
|---|---|
| `readonly` | `calendar.readonly` |
| `standard` / `dangerous` | `calendar` |

## Google Drive

- Lists files in **My Drive** (`corpora=user`); trashed files are excluded.
- `delete_file` moves to trash by default; `permanent=True` deletes immediately.
- Text extraction:

| Type | Content returned |
|---|---|
| `text/*` | Downloaded as-is |
| Google Docs | Exported as plain text |
| Google Sheets | Exported as CSV |
| Google Slides | Exported as plain text |
| Other binary files | Metadata only — use `download_file` for the bytes |

| Account mode | Scope |
|---|---|
| `readonly` | `drive.readonly` |
| `standard` / `dangerous` | `drive` |

## Outlook

- **Searches every folder** (`/me/messages`: Inbox, Sent, Archive, Drafts, custom folders). Deleted Items and Junk Email are excluded unless `include_spam_trash` is set (`--include-spam-trash` on the CLI). With a text/KQL query this exclusion is applied client-side, so iobox pages through extra results (up to 250, or 5 × `max_results`) to fill `max_results`.
- **Query syntax** is Microsoft Graph `$search` (KQL). Structured filters (from, to, dates, attachments) use `$filter`; Graph can't combine `$search` with `$filter`/`$orderby`, so when both are needed unread/category filters and ordering are applied client-side.
- **Message IDs are ImmutableIds** (`Prefer: IdType="ImmutableId"` on every Graph request), stable across folder moves.
- **Categories** map to iobox tags.
- **Mail filters (inbox rules) are not supported**; the filter methods raise `NotImplementedError`.
- **Bulk operations** (mark read, archive, trash, tag) use Graph `$batch`. Throttled items (HTTP 429) are retried up to 3 times, honouring `Retry-After` (capped at 30 s); items that still fail are reported together after the whole batch has run.
- **Incremental sync** (SDK `get_sync_state()` / `get_new_messages()`) uses a Graph delta link on the Inbox; an expired delta link triggers a full re-sync. `iobox email save --sync` uses the provider-neutral query window instead.
- **Attachments** on new drafts and sent messages: small files go in the create request; once they total more than 3 MB the rest are added to the saved draft, files over 3 MB through a chunked upload session. Sending always saves a draft first and then sends it.

| Account mode | Scopes |
|---|---|
| `readonly` | `Mail.Read` |
| `standard` / `dangerous` | `Mail.ReadWrite`, `Mail.Send` |

## Outlook Calendar

- Lists the default calendar's events in a date window (default: now to one year ahead), with recurring events expanded.
- **Text search is done client-side** over the window — Graph doesn't support `$search` on events.
- Incremental event sync is not implemented.

| Account mode | Scopes |
|---|---|
| `readonly` | `Calendars.Read` |
| `standard` / `dangerous` | `Calendars.ReadWrite` |

## OneDrive

- `delete_file` sends items to the OneDrive recycle bin; `permanent=True` deletes permanently (Graph `permanentDelete`, available on OneDrive for Business and SharePoint only).
- Not yet addable via `iobox space add` (`--drive` is rejected for `o365`). Add `"drive"` to an `o365` entry's `scopes` in the space TOML by hand, or use it through the [SDK](../sdk/providers.md#microsoft-365).

| Account mode | Scopes |
|---|---|
| `readonly` | `Files.Read.All` |
| `standard` / `dangerous` | `Files.ReadWrite.All` |

## Microsoft 365 tokens

Tokens are stored per account and tier at `~/.iobox/tokens/ACCOUNT/microsoft_token_{readonly|standard}.txt` (0600); `dangerous` accounts use the `standard` token. A `readonly` account never reuses a read-write token. Tokens from older iobox versions (`microsoft_token.txt`, `o365_token.txt`) are migrated into the `standard` tier on first use.

!!! warning
    Microsoft 365 providers are verified against the real python-o365 library, but have not yet been tested end-to-end against a real tenant.
