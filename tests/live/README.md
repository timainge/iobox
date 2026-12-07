# Live CLI tests

`run_tests.py` runs the iobox CLI as subprocesses against one real email account (slot)
of a workspace and prints a pass/fail summary. The script is the source of truth for the
scenarios; this file says how to run it and what it covers.

## Running

```bash
# Read-only (sections A, C, D, E)
IOBOX_HOME=~/kimchi.iobox IOBOX_LIVE_SLOT=tim.ainge-gmail python tests/live/run_tests.py --read-only

# Everything; section B sends mail to the account itself
iobox space mode tim.ainge-gmail dangerous
IOBOX_HOME=~/kimchi.iobox IOBOX_LIVE_SLOT=tim.ainge-gmail python tests/live/run_tests.py

# Trash test messages and delete test drafts afterwards
IOBOX_HOME=~/kimchi.iobox IOBOX_LIVE_SLOT=tim.ainge-gmail python tests/live/cleanup.py
```

- `IOBOX_HOME` — the iobox home holding the workspace (default `~/.iobox`).
- `IOBOX_LIVE_SLOT` — the email slot (see `iobox space status`); optional when the active
  workspace has one email account.
- The slot must already be signed in (`iobox space login`); the tests never start a sign-in.
- Every message the tests create has `[iobox-test-<session>]` in its subject, which is how
  `cleanup.py` finds them.

## What it covers

| Section | Scenarios |
|---|---|
| A — read | `space status`; `email search` (basic, `--verbose`, `--after/--before`, `--include-spam-trash`); cross-type `search`; `email save` (single, `-q` batch, `--plain`, `--attachments`, `--thread`, `--sync` twice) |
| B — write (skipped with `--read-only`) | `email send` (plain, HTML, attachment); `email forward`; `email draft create/list/delete`; `email label` star/unstar, read/unread; `email trash` / `untrash` |
| C — space management | `space create/list/use/status` in a throwaway `IOBOX_HOME`; a command with no accounts fails cleanly |
| D — calendar | `events list/get/save` on the workspace's calendar slot (skipped if none) |
| E — files | `files list/get/save` on the workspace's file slot (skipped if none) |

## Not covered yet (run by hand)

Added in 0.8 and only unit-tested so far (issue FU-18 in `.dev/issues.md`):

- [ ] `iobox email filters preview --from "@example.org" -d 90` lists senders and counts, no bodies
- [ ] `iobox email filters create --from ... --label iobox-test --apply-existing` labels current matches
- [ ] `iobox email filters list` shows it; `iobox email filters delete FILTER_ID` removes it
- [ ] `iobox email poll` returns a token; label a message by hand, then
      `iobox email poll --since TOKEN --label iobox-test --label-added` reports it
- [x] `iobox space login ACCOUNT` completes on a host reached only over SSH (verified 2026-12-07)

The runner targets Gmail; for Outlook see `.dev/testing-o365.md`.
