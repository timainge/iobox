# Multi-account

The headline use case: one assistant conversation that can see your personal *and* work accounts — mail, calendars, and drives — at once.

## Set up two accounts

```bash
iobox space create personal
iobox space add google personal@gmail.com --email --calendar --drive --read
iobox space add google work@gmail.com --email --calendar --drive --read
iobox space status
```

```
Space: personal (active)

#  Account                     Slot            Scopes                Mode      Status
-  --------------------------  --------------  --------------------  --------  ---------
1  google:personal@gmail.com   personal-gmail  email,calendar,drive  readonly  signed in
2  google:work@gmail.com       work-gmail      email,calendar,drive  readonly  signed in
```

That produces six [slots](../get-started/concepts.md#slot):

| | Email | Calendar | Files |
|---|---|---|---|
| personal@gmail.com | `personal-gmail` | `personal-gmail-cal` | `personal-gmail-drive` |
| work@gmail.com | `work-gmail` | `work-gmail-cal` | `work-gmail-drive` |

The server loads the workspace on every call, so the new accounts are available straight away.

## Fan-out (default)

Omit `provider` and a tool queries every slot of its type in parallel, then merges and sorts the results.

```text
User   → "Find every email from accountant@example.com across both accounts."
Claude → search_emails(query="from:accountant@example.com", days=90)
           ↳ personal-gmail and work-gmail in parallel
```

`search_workspace` goes further and fans out across *types* too:

```text
User   → "Everything about the Henderson project."
Claude → search_workspace(query="Henderson")
           ↳ email, calendar, and files across all six slots
```

Every result carries the `slot` it came from. If a slot fails — an expired token, a network error — the remaining slots still return, and the failure is appended to the results as `{"slot": ..., "error": ...}` so the assistant knows the answer is incomplete.

Batch tools (`batch_modify_labels`, `batch_forward_emails`, `batch_trash_emails`, `save_emails_by_query`) fan out the same way, then act on each message through the account it was found in.

## Targeting one account

Tools that search or list accept `provider="<slot-name>"` to query one account:

```text
User   → "What's on my work calendar next week?"
Claude → list_events(after="2026-11-02", before="2026-11-09", provider="work-gmail-cal")
```

Assistants discover slot names with `list_provider_slots`:

```json
{
  "workspace": "personal",
  "email":    [{"name": "personal-gmail", "mode": "readonly", "provider_class": "GmailProvider"},
               {"name": "work-gmail",     "mode": "readonly", "provider_class": "GmailProvider"}],
  "calendar": [{"name": "personal-gmail-cal", ...}, {"name": "work-gmail-cal", ...}],
  "file":     [{"name": "personal-gmail-drive", ...}, {"name": "work-gmail-drive", ...}]
}
```

### Single-item tools need a `provider`

Tools that act on one item — `get_email`, `get_event`, `get_file`, `send_email`, `create_event`, `trash_email`, the draft tools, … — need to know which account. With one account of that kind they use it. With several, they return an error naming the choices rather than guessing:

```json
{"error": "Workspace 'personal' has several email accounts (personal-gmail, work-gmail); choose one with provider/--provider."}
```

Pass the `slot` from the search result you're acting on:

```text
Claude → search_emails(query="invoice")              → [{"message_id": "18e4…", "slot": "work-gmail", …}]
Claude → get_email(message_id="18e4…", provider="work-gmail")
```

### Account modes

Each slot's `mode` limits what tools may do with it, on top of the server's `IOBOX_MODE`. A `readonly` account can be read but never changed; sending needs a `dangerous` account. Change it from a terminal with `iobox space mode SLOT MODE`.

## Multiple workspaces

Every tool except `list_workspaces` and `set_active_workspace` also accepts `workspace="<name>"` to query a workspace other than the active one. `list_workspaces` shows what's available, and `set_active_workspace` (`standard` mode) switches the default.

## Prompts that exercise this well

- *"List my workspaces and the provider slots in each."*
- *"Search both Gmail accounts for invoices this month and list them by sender."*
- *"Compare my personal and work calendars next week and find a free hour on Thursday."*
- *"What's the auth status of each slot?"* — calls `auth_status` (add *"check them live"* for `live=True`).
