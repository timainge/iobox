# email

Search, read, save, send, and organise email across the email accounts in a workspace (Gmail and Outlook).

```
iobox email COMMAND [ARGS] [OPTIONS]
```

## Subcommands

| Command | Mode | Description |
|---|---|---|
| [`search`](#search) | `readonly` | Search every email account (or one) |
| [`get`](#get) | `readonly` | Print one email as Markdown |
| [`save`](#save) | `readonly` | Save one message, a thread, or every match of a query as Markdown |
| [`label`](#label) | `standard` | Change read state, star, archive, or labels |
| [`untrash`](#trash-and-untrash) | `standard` | Restore from the trash |
| [`trash`](#trash-and-untrash) | `dangerous` | Move to the trash |
| [`send`](#send) | `dangerous` | Compose and send |
| [`forward`](#forward) | `dangerous` | Forward one email or every match of a query |
| [`draft list`](#drafts) | `readonly` | List drafts |
| [`draft create`](#drafts) | `standard` | Create a draft |
| [`draft delete`](#drafts) | `standard` | Delete a draft |
| [`draft send`](#drafts) | `dangerous` | Send a draft |
| [`poll`](#poll) | `readonly` | Messages that changed since a sync token (optionally: gained a label) |
| [`filters preview`](#filters) | `readonly` | What recent mail a Gmail filter would match, by sender |
| [`filters list`](#filters) | `readonly` | List Gmail filters |
| [`filters create`](#filters) | `standard` | Create a Gmail filter; optionally label current matches |
| [`filters delete`](#filters) | `standard` | Delete a Gmail filter |

The mode is the lowest one that allows the command, for both the global `--mode` and the account's own mode — see [access modes](index.md#access-modes).

**Which account?** `search` and the `-q` batch forms run across every email account; add `--provider SLOT` to use one. Commands that take a `MESSAGE_ID` or `DRAFT_ID`, and `send` / `draft create`, act on one account: the only one, or the one named with `--provider` when there are several. Search results show each message's slot — pass it as `--provider`.

---

## search

```
iobox email search QUERY [OPTIONS]
```

| Option | Short | Type | Default | Description |
|---|---|---|---|---|
| `QUERY` | | TEXT | *(required)* | Search text. Gmail search syntax on Gmail accounts; KQL / free text on Outlook |
| `--max` | `-n` | INT | `10` | Maximum results in total |
| `--days` | `-d` | INT | `7` | Days back to search |
| `--after` | | DATE | | Start date; overrides `--days` |
| `--before` | | DATE | | End date, inclusive |
| `--include-spam-trash` | | FLAG | | Include spam and trash (Outlook: Junk and Deleted Items) |
| `--provider` | | TEXT | all | Search one email slot only |
| `--verbose` | | FLAG | | Also show thread ID and labels |

The `--days` window always applies unless `--after` is given, so a query alone searches the last 7 days. `--before` is inclusive: `--after 2026-03-01 --before 2026-03-31` covers all of March. Results from every account are merged, newest first.

```bash
iobox email search "from:newsletter@example.com"
iobox email search "subject:invoice" -n 20 -d 30 --verbose
iobox email search "label:important" --after 2026-01-01 --before 2026-01-31
iobox email search "from:boss@example.com" --provider work-gmail
```

```
Found 1 email(s):

1. Weekly Digest - March 2026
   ID:   18e4a2b3c1d5f6a7  [you-gmail]
   From: newsletter@example.com
   Date: 2026-03-01 09:00
   Here's what happened this week in tech...
```

With `--verbose`, each result also shows `Thread:` (use it with `save --thread`) and `Labels:`.

### Gmail search syntax

| Operator | Example | Description |
|---|---|---|
| `from:` | `from:user@example.com` | Sender |
| `to:` | `to:me` | Recipient |
| `subject:` | `subject:invoice` | Subject |
| `label:` | `label:important` | Label |
| `has:attachment` | `has:attachment` | Only emails with attachments |
| `is:unread` | `is:unread` | Only unread emails |

Both providers search all mail; spam and trash are excluded unless `--include-spam-trash` is given. See [Provider behaviour](../reference/providers.md) for Outlook query details.

---

## get

Print one email as Markdown (HTML bodies are converted).

```
iobox email get MESSAGE_ID [--provider SLOT]
```

```bash
iobox email get 18e4a2b3c1d5f6a7 --provider you-gmail
```

---

## save

Save email as Markdown files. Give exactly one of `MESSAGE_ID`, `--thread`, or `--query`.

```
iobox email save [MESSAGE_ID] [OPTIONS]
```

| Option | Short | Type | Default | Description |
|---|---|---|---|---|
| `MESSAGE_ID` | | TEXT | | Save this message |
| `--thread` | | TEXT | | Save this thread as one file (thread ID from `search --verbose`) |
| `--query` | `-q` | TEXT | | Save every match (batch, across accounts) |
| `--max` | `-n` | INT | `10` | Maximum matches (batch) |
| `--days` | `-d` | INT | `7` | Days back to search (batch) |
| `--after` | | DATE | | Start date; overrides `--days` (batch) |
| `--before` | | DATE | | End date, inclusive (batch) |
| `--output` | `-o` | TEXT | `.` | Output directory (created if missing) |
| `--plain` | | FLAG | | Prefer the plain-text part over HTML |
| `--attachments` | | FLAG | | Also download attachments (single and batch; not threads) |
| `--attachment-types` | | TEXT | | Only these extensions, comma-separated (e.g. `pdf,docx`) |
| `--include-spam-trash` | | FLAG | | Include spam and trash (batch) |
| `--sync` | | FLAG | | Only fetch messages new since the last complete run (batch) |
| `--provider` | | TEXT | | Account to use; with `-q`, search only this account |

```bash
# One message
iobox email save 18e4a2b3c1d5f6a7 -o ./emails

# A thread, as one file named {subject-slug}_{thread_id}.md
iobox email save --thread 18e4a2b3c1d5f6a7 -o ./emails

# Every match, from every account
iobox email save -q "from:newsletter@example.com" -d 14 -n 50 -o ./emails

# With PDF and spreadsheet attachments
iobox email save -q "has:attachment from:reports@example.com" -o ./reports \
  --attachments --attachment-types pdf,xlsx
```

Each email is saved as `YYYY-MM-DD-subject-slug.md`, with YAML frontmatter (`from`, `to`, `subject`, `date`, `message_id`, `thread_id`, `labels`, and `cc` / `reply_to` when present). Attachments go to `attachments/{message_id}/` inside the output directory; inline parts (signature logos, `cid:` images) are skipped. See [Output format](../reference/output-format.md).

**Batch mode** skips messages already saved in the output directory (matched by the `message_id` in each file's frontmatter), lists what it saved with the slot each message came from, and exits with status 1 if any message failed.

**Incremental sync.** With `--sync`, iobox records the query, the start of the last complete run, and the IDs it saved in `.iobox-sync.json` in the output directory. Later runs with the **same query** search from the day before that run (instead of `--days` / `--after`) and skip messages already saved, so mail that arrived during the previous run isn't missed. The window only moves forward when a run is complete — every match saved, no account failed, and fewer than `--max` matches — otherwise the next run retries from the same point. Changing the query starts a fresh full sync.

```bash
iobox email save -q "label:important" -o ./important --sync
```

---

## label

Change read state, star, archive, or labels on one email, or on every match of `--query`.

```
iobox email label [MESSAGE_ID] [OPTIONS]
```

| Option | Short | Type | Default | Description |
|---|---|---|---|---|
| `MESSAGE_ID` | | TEXT | | Change this message |
| `--query` | `-q` | TEXT | | Change every match (batch) |
| `--max`, `--days`, `--after`, `--before` | | | `10`, `7` | Batch search window, as for `search` |
| `--mark-read` / `--mark-unread` | | FLAG | | Read state |
| `--star` / `--unstar` | | FLAG | | Star (Outlook: flag) |
| `--archive` | | FLAG | | Archive. Gmail removes the `INBOX` label; Outlook moves to the Archive folder |
| `--add` | | TEXT | | Add a label by name (created if missing on Gmail; Outlook: category) |
| `--remove` | | TEXT | | Remove a label by name (Outlook: category) |
| `--yes` | `-y` | FLAG | | Skip the batch confirmation prompt |
| `--provider` | | TEXT | | Account to use |

Give either `MESSAGE_ID` or `--query`, and at least one change. Several changes can be combined; `--mark-read` with `--mark-unread`, or `--star` with `--unstar`, is rejected.

```bash
iobox email label 18e4a2b3c1d5f6a7 --mark-read
iobox email label -q "from:newsletter@example.com" --star --archive --yes
iobox email label -q "subject:invoice" -d 30 --add "Finance"
```

---

## trash and untrash

Move email to the trash (`dangerous`), or restore it (`standard`).

```
iobox email trash   [MESSAGE_ID] [OPTIONS]
iobox email untrash [MESSAGE_ID] [OPTIONS]
```

| Option | Short | Type | Default | Description |
|---|---|---|---|---|
| `MESSAGE_ID` | | TEXT | | Message to trash / restore |
| `--query` | `-q` | TEXT | | Every match (batch) |
| `--max`, `--days`, `--after`, `--before` | | | `10`, `7` | Batch search window, as for `search` |
| `--yes` | `-y` | FLAG | | Skip the batch confirmation prompt |
| `--provider` | | TEXT | | Account to use |

Batch mode shows how many emails matched and asks before acting. Outlook trashes to Deleted Items and restores to the Inbox.

`untrash -q` only matches messages in the trash: Gmail queries are scoped with `in:trash` (unless they already have an `in:` operator), Outlook searches only Deleted Items.

```bash
iobox --mode dangerous email trash 18e4a2b3c1d5f6a7
iobox email untrash 18e4a2b3c1d5f6a7
iobox --mode dangerous email trash -q "from:spam@example.com" -d 30
iobox email untrash -q "from:boss@example.com" -d 30 --provider you-gmail
```

---

## send

Compose and send an email. Needs `dangerous` for the run **and** for the sending account.

```
iobox email send --to ADDRESS --subject TEXT (--body TEXT | --body-file PATH) [OPTIONS]
```

| Option | Short | Type | Default | Description |
|---|---|---|---|---|
| `--to` | `-t` | TEXT | *(required)* | Recipient address(es), comma-separated |
| `--subject` | `-s` | TEXT | *(required)* | Subject line |
| `--body` | `-b` | TEXT | | Body text |
| `--body-file` | `-f` | TEXT | | Read the body from a file; a `.html`/`.htm` file is sent as HTML |
| `--cc` | | TEXT | | CC recipients, comma-separated |
| `--bcc` | | TEXT | | BCC recipients, comma-separated |
| `--html` | | FLAG | | Send the body as HTML |
| `--attach` | | TEXT | | File to attach (repeatable) |
| `--provider` | | TEXT | | Account to send from |

Give exactly one of `--body` or `--body-file`. Missing body or attachment files are reported before anything is sent.

```bash
iobox space mode you-gmail dangerous     # once

iobox --mode dangerous email send --to recipient@example.com -s "Hello" -b "Hi there!"
iobox --mode dangerous email send --to team@example.com -s "Invoice" \
  -f ./invoice.html --attach ./invoice.pdf --attach ./usage.xlsx --provider work-gmail
```

```
Sent from you-gmail. Message ID: 18e4a2b3c1d5f6a7
```

---

## forward

Forward one email, or every match of `--query`. Needs `dangerous`.

```
iobox email forward [MESSAGE_ID] --to ADDRESS [OPTIONS]
```

| Option | Short | Type | Default | Description |
|---|---|---|---|---|
| `MESSAGE_ID` | | TEXT | | Message to forward |
| `--to` | `-t` | TEXT | *(required)* | Recipient address |
| `--query` | `-q` | TEXT | | Forward every match (batch) |
| `--max`, `--days`, `--after`, `--before` | | | `10`, `7` | Batch search window, as for `search` |
| `--note` | | TEXT | | Text to put above the forwarded email |
| `--yes` | `-y` | FLAG | | Skip the batch confirmation prompt |
| `--provider` | | TEXT | | Account to use |

Batch mode asks `Forward N email(s) to RECIPIENT?` first. Each message is forwarded from the account it was found in; if some fail, the rest still go out, failures are printed to stderr, and the command exits with status 1.

```bash
iobox --mode dangerous email forward 18e4a2b3c1d5f6a7 --to colleague@example.com --note "FYI"
iobox --mode dangerous email forward -q "from:reports@example.com" --to team@example.com -d 7
```

---

## Drafts

```
iobox email draft list   [--max N] [--provider SLOT]
iobox email draft create --to ADDRESS --subject TEXT (--body TEXT | --body-file PATH) [OPTIONS]
iobox email draft send   DRAFT_ID [--provider SLOT]
iobox email draft delete DRAFT_ID [--provider SLOT]
```

Drafts live on one account, so every draft command uses the only email account or the one named with `--provider`.

| Command | Mode | Notes |
|---|---|---|
| `draft list` | `readonly` | `-n/--max` (default `10`) |
| `draft create` | `standard` | Same options as [`send`](#send) |
| `draft delete` | `standard` | Deletes permanently |
| `draft send` | `dangerous` | Sending a draft is outbound mail |

```bash
iobox email draft create --to recipient@example.com -s "Draft Report" -f ./report.txt
iobox email draft list
iobox --mode dangerous email draft send r18e4a2b3c1d5f6a7
iobox email draft delete r18e4a2b3c1d5f6a7
```

```
Found 2 draft(s) on you-gmail:

ID: r18e4a2b3c1d5f6a7
  Subject: Draft Report
  Preview: Here is the quarterly report for...
```

---

## poll

Report the messages that changed on one account since a sync token. Run it without `--since` to get a starting token, then pass the token it prints each time.

```
iobox email poll [--since TOKEN] [--label NAME [--label-added]] [--provider SLOT]
```

| Option | Description |
|---|---|
| `--since` | Sync token from the previous poll (a Gmail historyId / Outlook delta link). Omit to print a starting token |
| `--label` | Gmail: only messages that carry this label |
| `--label-added` | Gmail: also report existing mail that *gained* `--label` after it arrived (labelled by hand, or by a filter run later). Needs `--label` |

By default only newly arrived mail is reported. When the token is too old (Gmail keeps about a week of history) the command prints a fresh token and exits with status `2`; search instead to catch up (e.g. `iobox email search "label:gn-ingest"`).

```bash
iobox email poll --provider you-gmail
# Sync token: 4512930
iobox email poll --provider you-gmail --since 4512930 --label gn/ingest --label-added
```

```
2 message(s) changed on you-gmail:
  19a4c2f0e1b2d3a4
  19a4c31b7c8d9e0f
Sync token: 4513377
```

---

## Filters

Gmail filters act on mail as it arrives. Preview a filter first to see which senders it catches, then create it. Outlook accounts report "not supported" (inbox rules are not implemented yet).

```
iobox email filters preview CRITERIA [--days N] [--provider SLOT]
iobox email filters list   [--provider SLOT]
iobox email filters create CRITERIA ACTIONS [--apply-existing [--days N]] [--provider SLOT]
iobox email filters delete FILTER_ID [--provider SLOT]
```

| Criteria | Description |
|---|---|
| `--from` | Sender(s), Gmail filter syntax: `news@x.com OR @y.org` |
| `--to` | Recipient(s) |
| `--subject` | Subject words |
| `-q/--query` | Any Gmail search query, e.g. `list:news.example.com` |
| `--has-attachment` | Only mail with attachments |

| Action | Description |
|---|---|
| `--label NAME` | Apply a label (created if missing) |
| `--skip-inbox` | Archive matching mail |
| `--mark-read` | Mark it read |
| `--never-spam` | Never send it to spam |

- **`preview`** runs the filter's search over the last `-d/--days` (default `90`) and lists each sender with a count, display names and up to three sample subjects and dates. It reads message headers only, never bodies, and works in `readonly` mode.
Every command that takes criteria needs at least one of them; `create` also needs at least one action.

- **`create`** returns the existing filter when an identical one is already there, rather than adding a duplicate. Gmail filters only touch new mail; `--apply-existing` (which needs `--label`) also adds `--label` to matching mail from the last `-d/--days` days (default `90`, up to 5,000 messages). Only the label is applied to existing mail, not the other actions.
- **`delete`** removes the filter; mail it already labelled keeps its labels.

Creating and deleting filters needs Gmail's `gmail.settings.basic` permission. Accounts signed in before iobox 0.8 don't have it: `create` and `delete` stop with *"Re-consent needed for filters"*. Run `iobox space login ACCOUNT` once; the new sign-in keeps every permission the account already had. Reading (`preview`, `list`) works without it.

```bash
iobox email filters preview --from "@public.digital OR @apolitical.co" --days 180
iobox email filters create --from "@public.digital OR @apolitical.co" \
    --label gn/ingest --skip-inbox --apply-existing
iobox email filters list
iobox email filters delete ANe1BmhPZ6sE3l8kz9yZw
```

```
Query: from:(@public.digital OR @apolitical.co)
14 message(s) in the last 180 days from 2 sender(s) on you-gmail:

     9  hello@public.digital (Public Digital)
        2026-11-28 09:02  Public Digital weekly: service design at scale
        2026-11-21 09:01  Public Digital weekly: what we learned in 2026
        2026-11-14 09:00  Public Digital weekly: platforms
...
```
