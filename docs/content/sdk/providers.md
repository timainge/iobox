# Providers

Providers are the per-service backends. There are three independent abstract base classes — one per resource type — so an account can mix ecosystems (Gmail for mail, OneDrive for files).

| ABC | Implementations | Module |
|---|---|---|
| `EmailProvider` | `GmailProvider`, `OutlookProvider` | `iobox.providers.google.email`, `iobox.providers.o365.email` |
| `CalendarProvider` | `GoogleCalendarProvider`, `OutlookCalendarProvider` | `iobox.providers.google.calendar`, `iobox.providers.o365.calendar` |
| `FileProvider` | `GoogleDriveProvider`, `OneDriveProvider` | `iobox.providers.google.files`, `iobox.providers.o365.files` |

All ABCs live in `iobox.providers.base` and are re-exported from `iobox.providers`.

## Using a provider directly

Use a provider directly when you only need one account, or for writes. Every provider takes an `auth=` object — `GoogleAuth` or `MicrosoftAuth` — which requires the `account` the token belongs to. Tokens are read from `~/.iobox/tokens/ACCOUNT/` (or `$IOBOX_HOME`), so providers built this way share tokens with your workspace. (To get a provider for an account already in a workspace, `load_workspace().slot("email", "you-gmail").provider` is simpler — see [Workspace](workspace.md#writes).)

### Google

All Google providers for one account share a `GoogleAuth`, which owns one token per (account, tier):

```python
from iobox.modes import get_google_scopes
from iobox.providers.google.auth import GoogleAuth
from iobox.providers.google.email import GmailProvider
from iobox.providers.google.files import GoogleDriveProvider
from iobox.providers.base import EmailQuery, FileQuery

auth = GoogleAuth(
    account="you@gmail.com",
    scopes=get_google_scopes(["email", "drive"], "standard"),
    tier="standard",                        # token_standard.json
)

gmail = GmailProvider(auth=auth)
drive = GoogleDriveProvider(auth=auth, mode="standard")   # mode gates writes

msgs = gmail.search_emails(EmailQuery(raw_query="has:attachment newer_than:7d", max_results=20))
docs = drive.list_files(FileQuery(text="quarterly report"))
```

!!! note
    Calendar and Drive providers also take `mode=` (default `"readonly"`), which gates their write methods independently of the token. Pass `mode="standard"` to enable writes.

!!! note
    `GoogleAuth` defaults `credentials_dir` to the iobox home (`~/.iobox`, or `$IOBOX_HOME`). Pass another directory only to keep tokens separate from your workspace.

### Microsoft 365

```python
from iobox.providers.o365.auth import MicrosoftAuth, get_microsoft_scopes
from iobox.providers.o365.calendar import OutlookCalendarProvider
from iobox.providers.o365.email import OutlookProvider
from iobox.providers.o365.files import OneDriveProvider

auth = MicrosoftAuth(
    account="you@company.com",
    scopes=get_microsoft_scopes(["email", "calendar", "drive"], "readonly"),
    mode="readonly",                       # microsoft_token_readonly.txt
)
outlook  = OutlookProvider(auth=auth)
calendar = OutlookCalendarProvider(auth, mode="readonly")
onedrive = OneDriveProvider(auth, mode="readonly")
```

Requires `pip install 'iobox[outlook]'` and `OUTLOOK_CLIENT_ID` in the environment (`OUTLOOK_TENANT_ID` and `OUTLOOK_CLIENT_SECRET` are optional).

!!! note "No provider factory"
    `iobox.providers.get_provider()` was removed in 0.8. Build providers with an auth object as above, or take them from a workspace slot.

## EmailProvider

| Group | Methods |
|---|---|
| Read | `search_emails(query)`, `get_email_content(message_id, preferred_content_type)`, `batch_get_emails(ids)`, `get_thread(thread_id)`, `download_attachment(message_id, attachment_id)`, `get_profile()` |
| Send & drafts | `send_message(to, subject, body, cc, bcc, content_type, attachments)`, `forward_message(message_id, to, comment)`, `create_draft(…)`, `list_drafts()`, `send_draft(id)`, `delete_draft(id)` |
| Organise | `mark_read`, `set_star`, `archive`, `trash`, `untrash`, `add_tag`, `remove_tag`, `list_tags`, `create_tag`, and `batch_*` variants |
| Sync | `get_sync_state()`, `get_new_messages(sync_token)`, `get_new_messages_with_token(sync_token)` |
| Filters (Gmail) | `preview_filter(criteria, days=90)`, `list_filters()`, `create_filter(criteria, action, *, apply_to_existing=False, days=90)`, `delete_filter(filter_id)` |

Tags map to Gmail labels and Outlook categories.

### Polling a label (Gmail)

`GmailProvider.get_new_messages(...)` and `get_new_messages_with_token(...)` take keyword-only `history_types` (default `["messageAdded"]`) and `label` (a label *name*). With `history_types=["messageAdded", "labelAdded"]` and `label="gn/ingest"` they report messages that arrived with the label **and** existing messages that gained it later — labelled by hand, or by a filter run after the fact. Both return `None` when the token has expired; fall back to a search. These keywords are Gmail-only (`GmailProvider.SUPPORTS_HISTORY_FILTERS` is `True`); `OutlookProvider`'s sync methods take just the token.

```python
from iobox.workspace import load_workspace

ws = load_workspace()
gmail = ws.get_email_provider("you-gmail")
token = gmail.get_sync_state()
...
result = gmail.get_new_messages_with_token(
    token, history_types=["messageAdded", "labelAdded"], label="gn/ingest"
)
if result is None:
    ...  # expired: search "label:gn-ingest" and take a fresh get_sync_state()
else:
    message_ids, token = result
```

### Filters (Gmail)

```python
from iobox.providers import FilterAction, FilterCriteria, MissingScopeError

criteria = FilterCriteria(from_addr="@public.digital OR @apolitical.co")
gmail.preview_filter(criteria, days=180)   # senders, counts, sample subjects; headers only
try:
    gmail.create_filter(
        criteria,
        FilterAction(add_label="gn/ingest", remove_inbox=True),
        apply_to_existing=True,             # also label matches from the last `days` days
    )
except MissingScopeError:
    ...  # signed in before 0.8: run `iobox space login ACCOUNT` once
```

`create_filter` returns `{"id", "criteria", "action", "status": "created" | "exists", "applied_count"?}`; an identical existing filter is returned rather than duplicated. `delete_filter(filter_id)` returns `{"id", "status": "deleted"}`. `preview_filter` and `list_filters` work with any token; `create_filter` and `delete_filter` need the optional `gmail.settings.basic` scope and raise `MissingScopeError` (a `PermissionError`) when the saved sign-in lacks it. Outlook providers raise `NotImplementedError` for the filter methods.

## CalendarProvider

| Group | Methods |
|---|---|
| Read | `list_events(query)`, `get_event(event_id)`, `get_profile()` |
| Write | `create_event(title, start, end, *, all_day, description, location, attendees)`, `update_event(event_id, updates)`, `delete_event(event_id)`, `rsvp(event_id, response)` |
| Sync | `get_sync_state()`, `get_new_events(sync_token)` |

## FileProvider

| Group | Methods |
|---|---|
| Read | `list_files(query)`, `get_file(file_id)`, `get_file_content(file_id)` → text, `download_file(file_id)` → bytes |
| Write | `upload_file(local_path, *, parent_id, name)`, `update_file(file_id, local_path)`, `delete_file(file_id, *, permanent=False)`, `create_folder(name, *, parent_id)` |

## Return conventions

- Email write methods return `{"message_id": ..., "status": ...}` — read `message_id`, not `id`.
- Email reads return `EmailData` with the sender under **`from_`** (to avoid the Python keyword). See [Types](types.md#emaildata).
- Calendar and file writes return the resulting `Event` / `File`.

## Implementing a provider

Subclass the relevant ABC and implement every abstract method. To make it available to workspaces, wrap it in a `ProviderSlot` (see [building a workspace by hand](workspace.md#loading-a-workspace)). Per-provider behaviour differences are listed in [Provider behaviour](../reference/providers.md).
