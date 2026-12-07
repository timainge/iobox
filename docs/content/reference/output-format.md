# Output Format

Every resource iobox saves is a Markdown file with YAML frontmatter. The frontmatter carries structured metadata (for scripts, static-site generators, or LLM retrieval); the body carries the content.

## Email

Produced by `iobox email save`, the `save_email` / `save_emails_by_query` MCP tools, and `convert_email_to_markdown` in the SDK.

```markdown
---
attachments:
- filename: report.pdf
  mime_type: application/pdf
cc: team@example.com
date: Mon, 05 Jan 2026 09:00:00 +0000
from: Newsletter <newsletter@example.com>
labels:
- INBOX
- CATEGORY_UPDATES
message_id: 18e4a2b3c1d5f6a7
saved_date: '2026-01-06T10:30:00.123456'
subject: 'Re: Weekly Digest'
thread_id: 18e4a2b3c1d5f6a7
to: you@gmail.com
---

# Re: Weekly Digest

Here's what happened this week…
```

The frontmatter is written with a YAML serialiser (keys sorted), so it is always valid YAML: values that would otherwise be misread — `Re: …` subjects, `yes`, `12345`, `# …`, multi-line text — are quoted and load back as the exact original strings.

| Field | Notes |
|---|---|
| `message_id`, `thread_id` | Provider IDs. Outlook IDs are ImmutableIds. |
| `from`, `to`, `subject`, `date` | As in the message headers |
| `cc`, `reply_to` | Only when present |
| `labels` | Gmail labels, or Outlook categories |
| `attachments` | `{filename, mime_type}` for every attachment part of the message (inline parts included; `[]` when there are none), whether or not the files are downloaded |
| `saved_date` | When the file was written |

HTML bodies are converted to Markdown; plain-text bodies are kept as-is.

**Filenames:** `YYYY-MM-DD-subject-slug.md`. The date comes from the message's `date` (RFC 2822 headers, with or without a weekday, or ISO 8601 as returned by Outlook); if it can't be parsed, today's date is used. When the subject is missing or has no usable characters (e.g. `!!!`), the message ID — with characters outside `A-Z a-z 0-9 _ -` replaced by `_` — takes its place. If the name exists, a numeric suffix is added (`…_1.md`). Batch saves skip messages whose `message_id` already appears in a file in the output directory.

**Threads** (`save_thread`, `iobox email save --thread`) are written as a single file containing every message in order, each under a `## From: SENDER — DATE` heading (with `**To:**` / `**Cc:**` lines) and separated by `---`. Thread frontmatter has `thread_id`, `subject` (the first message's), `message_count`, `date_start`, `date_end`, `labels` (every label used in the thread) and `saved_date`.

### Attachments

With attachment downloads enabled, files are written to `OUTPUT_DIR/attachments/MESSAGE_ID/`. Inline parts — signature logos, `cid:` images — are skipped unless you ask for them (`include_inline=True`). A type filter (`--attachment-types pdf,docx`, `attachment_types="pdf,docx"`) is case-insensitive and skips attachments that have no extension.

Both the message-ID directory and attachment filenames are sanitised: characters other than letters, digits, `_`, `-`, `.` and space become `_`; `.`/`..`/empty names get a fallback name; trailing dots and spaces are removed; Windows device names (`CON`, `NUL`, `COM1`, … — checked against the part before the first dot) get a `_` prefix; names are capped at 240 UTF-8 bytes, keeping the extension. Paths that would resolve outside the output directory are refused.

The `save_email` MCP tool returns a manifest so callers don't have to walk the directory:

```json
{
  "markdown_path": "emails/2026-01-05-weekly-digest.md",
  "attachments": [
    {"filename": "report.pdf", "path": "emails/attachments/18e4…/report.pdf",
     "inline": false, "mime_type": "application/pdf", "size": 48213}
  ]
}
```

## Event

Produced by `iobox events save`, the `save_event` MCP tool, and `convert_event_to_markdown` in the SDK.

```markdown
---
all_day: false
attendees:
- email: alice@example.com
  name: Alice
  response_status: accepted
end: '2026-03-16T12:00:00+11:00'
id: abc123
location: Conference Room A
meeting_url: https://meet.google.com/abc-defg-hij
organizer: boss@example.com
provider_id: google_calendar
resource_type: event
saved_date: '2026-03-24'
start: '2026-03-16T10:00:00+11:00'
status: confirmed
title: Q4 Planning Session
url: https://www.google.com/calendar/event?eid=…
---

# Q4 Planning Session

Review Q4 plans and finalise budget allocations.
```

Keys are sorted. The body is a `# title` heading followed by the event description. `recurrence` (an RRULE) is included for recurring events; other fields with no value are omitted, except `all_day` and `attendees`.

## File

Produced by `iobox files save`, the `save_file` MCP tool, and `convert_file_to_markdown` in the SDK. The CLI command and the MCP tool both save metadata only; the MCP `get_file_content` tool (or `FileProvider.get_file_content()`) returns the text.

```markdown
---
id: 1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs
is_folder: false
mime_type: application/vnd.google-apps.document
name: Q4 Planning Notes
parent_id: 0AFolderId
provider_id: google_drive
resource_type: file
saved_date: '2026-03-24'
size: 0
title: Q4 Planning Notes
url: https://docs.google.com/document/d/1Bxi…/edit
---

# Q4 Planning Notes

Key decisions from the Q4 planning session…
```

Keys are sorted; `path`, `parent_id` and `url` are omitted when empty. The body is a `# title` heading, followed by the file's text when the `File` passed in has `content` set (truncated at 10,000 characters). See [Provider behaviour](providers.md#google-drive) for which file types yield text.
