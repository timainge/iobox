# Testing O365 / Outlook Support

## What the current test suite covers

All existing tests are **unit tests with mocks** — they exercise logic paths in
`OutlookProvider` and `GmailProvider` but never touch a real Microsoft Graph
endpoint. Coverage includes:

- `_message_to_email_data` field normalization
- `search_emails` / `get_email_content` / `batch_get_emails` / `get_thread`
- `send_message` / `forward_message` / draft CRUD
- `mark_read` / `set_star` / `archive` / `trash` / `untrash`
- `add_tag` / `remove_tag` / `list_tags`
- Delta sync: normal response, 410-Gone fallback, multi-page paging
- Query translation: `$filter` vs `$search` path selection, `raw_query` passthrough
- Provider contract: both providers implement all ABC methods, return correct types
- Markdown parity: identical `EmailData` content produces identical markdown

What the mocks **cannot** verify:

- OData filter expressions accepted by Graph (e.g. the `categories/any` lambda)
- `$filter` + `$search` mutual exclusion enforcement
- ImmutableId header actually preventing ID rotation across folder moves
- Delta token lifetime and 410 recovery in a live environment
- python-o365 `Query` builder fluent API behavior vs our mock assumptions
- Auth token refresh across the full MSAL/O365 lifecycle

---

## Option A — Microsoft 365 Developer Program (recommended)

Free 90-day renewable sandbox tenant. Full M365 environment with dummy users and
pre-seeded email data. The right tool for a real live test suite.

### Setup steps

1. Sign up at https://developer.microsoft.com/microsoft-365/dev-program
   - Use a personal Microsoft account (not a work/school account)
   - Choose "Instant sandbox" — pre-populated with users and sample data
   - Tenant domain will be something like `youralias.onmicrosoft.com`

2. Register an app in Entra ID (Azure AD)
   - Go to https://entra.microsoft.com → App registrations → New registration
   - Name: `iobox-dev`
   - Supported account types: "Accounts in this organizational directory only"
   - Redirect URI: `http://localhost` (for browser flow) or skip (for device-code flow)
   - After creation, note the **Application (client) ID** and **Directory (tenant) ID**

3. Add API permissions
   - API permissions → Add a permission → Microsoft Graph → Delegated
   - Add: `User.Read`, `Mail.ReadWrite`, `Mail.Send`, `Calendars.ReadWrite`, `Files.ReadWrite.All`
     (readonly accounts request only `Mail.Read`, `Calendars.Read`, `Files.Read.All`)
   - Authentication → Allow public client flows: **Yes** (needed for the device-code flow)
   - Click "Grant admin consent for [tenant]"

4. Configure iobox
   ```
   OUTLOOK_CLIENT_ID=<Application (client) ID>
   OUTLOOK_TENANT_ID=<Directory (tenant) ID>
   # OUTLOOK_CLIENT_SECRET is optional for public-client (desktop) flows
   ```

5. Add the account to a throwaway workspace and sign in. `--no-browser` uses the
   device-code flow (works in any terminal; it is the default over SSH):
   ```bash
   export IOBOX_HOME=~/o365-test.iobox
   iobox space create o365-test
   iobox space add o365 admin@youralias.onmicrosoft.com --email --calendar --drive --no-browser
   iobox space status        # note the slot names, e.g. admin-outlook
   ```

6. Verify with a search:
   ```bash
   iobox email search "from:megan@youralias.onmicrosoft.com" -n 5 --provider <slot>
   ```
   The sandbox tenant has pre-seeded emails from dummy users like Megan, Adele, etc.

### Sandbox tenant renewal

The sandbox auto-renews every 90 days if you have active developer usage. If it
expires, re-create it and re-run the app registration steps.

---

## Option B — VCR-style recorded HTTP cassettes

Capture real Graph HTTP traffic once; replay in CI without a live tenant.

### Setup

```bash
uv add --dev pytest-recording vcrpy
```

### Usage pattern

```python
# tests/live/test_outlook_vcr.py
import pytest

@pytest.mark.vcr()
def test_search_emails_from_filter():
    ws = load_workspace()                       # from iobox.workspace
    provider = ws.slot("email", "<slot>").provider
    results = provider.search_emails(EmailQuery(from_addr="megan@contoso.com"))
    assert len(results) > 0
    assert all("@" in r["from_"] for r in results)
```

Run once with a live tenant to record:
```bash
uv run pytest tests/live/test_outlook_vcr.py --record-mode=once
```

Subsequent runs replay from cassettes in `tests/cassettes/` — no tenant needed.

### Caveats

- Cassettes contain real auth tokens — add `tests/cassettes/` to `.gitignore` or
  scrub tokens from the YAML before committing
- Write operations (send, delete) need `record-mode=none` stubs or careful cassette
  management to avoid replaying destructive ops
- Best suited for read path verification; delta sync is tricky to cassette reliably

---

## Option C — Graph Explorer (manual validation only)

https://developer.microsoft.com/en-us/graph/graph-explorer

Good for manually testing OData filter expressions before writing code. Runs as a
Microsoft demo user — no tenant needed. Cannot be automated.

Useful for validating:
- `$filter=categories/any(c:c eq 'Work')` syntax
- `$search="from:alice"` KQL syntax
- Delta endpoint URL structure
- Response shapes for attachments, categories, flags

---

## Live test suite plan

`tests/live/run_tests.py` runs CLI scenarios against one email slot
(`IOBOX_LIVE_SLOT`). It was written against Gmail; first try it as-is on the
Outlook slot, then fix what is Gmail-specific (search syntax, indexing delays):

```bash
IOBOX_HOME=~/o365-test.iobox IOBOX_LIVE_SLOT=<slot> python tests/live/run_tests.py --read-only
iobox space mode <slot> dangerous   # Section B sends mail
IOBOX_HOME=~/o365-test.iobox IOBOX_LIVE_SLOT=<slot> python tests/live/run_tests.py
IOBOX_HOME=~/o365-test.iobox IOBOX_LIVE_SLOT=<slot> python tests/live/cleanup.py
```

Scenarios to cover (all take `--provider <slot>`):

| # | Scenario | Command |
|---|----------|---------|
| 1 | Auth status | `iobox space status` |
| 2 | Search by sender | `iobox email search "from:megan@..."` |
| 3 | Search unread (KQL — confirm the syntax Graph accepts) | `iobox email search "isread:false"` |
| 4 | Search by category (KQL — confirm) | `iobox email search "category:Work"` |
| 5 | Save single email | `iobox email save <id> -o /tmp/out` |
| 6 | Save by query | `iobox email save -q "subject:Test" -o /tmp/out` |
| 7 | Save thread | `iobox email save --thread <conversation-id> -o /tmp/out` |
| 8 | Send email | `iobox email send --to ... -s ... -b ...` |
| 9 | Forward email | `iobox email forward <id> --to ...` |
| 10 | Create draft (with a >3 MB attachment) | `iobox email draft create --to ... -s ... -b ... --attach big.pdf` |
| 11 | List drafts | `iobox email draft list` |
| 12 | Send draft | `iobox email draft send <draft-id>` |
| 13 | Delete draft | `iobox email draft delete <draft-id>` |
| 14 | Mark read / flag / archive | `iobox email label <id> --mark-read --star --archive` |
| 15 | Add / remove category | `iobox email label <id> --add Work` / `--remove Work` |
| 16 | Trash / untrash | `iobox email trash <id>` / `iobox email untrash <id>` |
| 17 | Batch untrash only touches Deleted Items | `iobox email untrash -q "subject:Test" -y` |
| 18 | Delta sync | `iobox email poll` then `iobox email poll --since <token>` |
| 19 | Calendar | `iobox events list`, `create`, `rsvp`, `delete` |
| 20 | OneDrive | `iobox files list`, `upload`, `mkdir`, `save`, `delete` |
| 21 | Readonly scopes | `space add ... --read`; check a write is refused and the token has no `*.ReadWrite` |

Most likely to catch real bugs vs mocks: #2–4 (KQL quoting, `$filter`/`$search`
combination, `any()` filters), #7 and #12 (ImmutableId of conversations and of
drafts after send), #10 (upload sessions), #17–18 (Deleted Items filter, delta
410 recovery), #19 (`calendarView` ordering, RSVP), #20 (`permanentDelete`).

---

## What to verify with a live tenant

The open list is **FU-15** in [issues.md](issues.md), plus every O365-* and
FU-11..14 row marked "needs live-tenant verification". Earlier items in this
file (label filter dropped, `from_` key, inbox-only search) are fixed.

When every scenario passes, record it in CHANGELOG and lift the version cap
(see CLAUDE.md → Version Policy).
