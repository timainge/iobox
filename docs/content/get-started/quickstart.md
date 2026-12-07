# Quick Start

From zero to searching your email, calendar, and files in about five minutes. This walkthrough uses a single Google account; Microsoft 365 works the same way once [connected](connect-microsoft.md).

**Before you start:** [install iobox](installation.md) and save your Google OAuth client as `~/.iobox/credentials.json` ([how](connect-google.md#1-create-an-oauth-client)).

!!! note "Upgrading from 0.7?"
    The single-account email commands and `CREDENTIALS_DIR` setup are gone. See [Migrating to 0.8](../reference/migrating-0.8.md).

## 1. Create a workspace and add an account

```bash
iobox space create personal
iobox space add google you@gmail.com --email --calendar --drive --read
```

A browser window opens for Google consent (over SSH, iobox prints a URL instead — see [Signing in over SSH](connect-google.md#signing-in-over-ssh-or-without-a-browser)). When it's done:

```bash
iobox space status
```

```
Space: personal (active)

#  Account               Slot       Scopes                Mode      Status
-  --------------------  ---------  --------------------  --------  ---------
1  google:you@gmail.com  you-gmail  email,calendar,drive  readonly  signed in
```

`--read` makes this a read-only account. To create drafts, change labels, or send mail later, use `iobox space mode` — see [access modes](concepts.md#access-modes).

## 2. List calendar events

```bash
iobox events list --after 2026-01-01 --before 2026-02-01
```

```
Title                                    Start             End               Account
--------------------------------------------------------------------------------------------
Quarterly planning                       2026-01-12 10:00  2026-01-12 11:00  you-gmail-cal
    id: 5k2v9m1q8r7t6s5p4o3n2m1l0k
Dentist                                  2026-01-20 15:30  2026-01-20 16:00  you-gmail-cal
    id: 7h3j2k1l0m9n8b7v6c5x4z3a2s
```

Every calendar in the workspace is queried in parallel. Add `--provider you-gmail-cal` to target just one.

## 3. Search files

```bash
iobox files list "budget"
```

## 4. Search and save email

Search every email account in the workspace with Gmail syntax:

```bash
iobox email search "from:newsletter@example.com" -d 30
```

```
Found 1 email(s):

1. Weekly Digest
   ID:   18e4a2b3c1d5f6a7  [you-gmail]
   From: newsletter@example.com
   Date: 2026-01-05 09:00
   Here's what happened this week…
```

And save the results as Markdown:

```bash
iobox email save -q "from:newsletter@example.com" -d 30 -o ./emails
ls ./emails
```

Each file has YAML frontmatter and a Markdown body:

```markdown
---
attachments: []
date: Mon, 05 Jan 2026 09:00:00 +0000
from: newsletter@example.com
labels:
- INBOX
message_id: 18e4a2b3c1d5f6a7
saved_date: '2026-01-06T08:15:02.114312'
subject: Weekly Digest
thread_id: 18e4a2b3c1d5f6a7
to: you@gmail.com
---

# Weekly Digest

Here's what happened this week…
```

Run the same `save` with `--sync` later to fetch only new messages.

Or search everything at once — email, events, and files:

```bash
iobox search "budget"
```

## 5. Pick your interface

You now have a working workspace. Use it from wherever suits you:

- **[Connect Claude Desktop](../mcp/index.md)** — ask *"What's on my calendar next week, and is there anything in my email I need to prepare?"*
- **[Explore the CLI](../cli/index.md)** — every command, option, and access mode.
- **[Use the Python SDK](../sdk/index.md)** — load the workspace in your own code.
