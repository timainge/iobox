# Plan: Gmail filters, label-added sync, and sign-in on a headless machine

**For:** an agent working in the iobox repo (`~/Projects/iobox`).
**From:** the good-news project (`~/Projects/news`), which reads newsletters through iobox in readonly mode.
**Status:** built in 0.8.0 (commit `88a1e35`); live acceptance and the release tag are still open — see
[Progress](#progress). iobox's own CLAUDE.md, invariants and version policy apply; where this file
disagrees with them, they win and this file should be updated.

## Progress

| Item | State |
|---|---|
| R1 filters — provider (`google/_filters.py`), SDK (`FilterCriteria`, `FilterAction`), CLI `email filters`, MCP tools | done; Outlook raises "not supported" |
| R1.2 scope — `gmail.settings.basic` as an *optional* standard scope (`modes.OPTIONAL_SCOPES`); `MissingScopeError` asks for `space login` | done (deviation: optional, so existing tokens keep loading) |
| R1.3 preview (headers only, readonly) · R1.4 backfill (`--apply-existing`) · R1.6 idempotent create | done |
| R2 `history_types` / `label` on `get_new_messages[_with_token]`; CLI `email poll`, MCP `poll_emails` | done |
| R3 `--no-browser` (paste-back; device code for Microsoft), `--port` + printed `ssh -L` line; SSH sessions default to no-browser | done |
| R3 check — readonly session uses a `token_standard.json` | done (`GoogleAuth` falls back to the standard tier) |
| Unit tests, `make check` green | done (`test_gmail_filters`, `test_history_sync`, `test_headless_login`, MCP/CLI tests) |
| Manual run on a real account (steps 1–5 below) | **not recorded** — no live scenarios for filters/poll in `tests/live/` |
| `space login` completed on an SSH-only host | done 2026-12-07 (readonly tokens for good-news created over SSH) |
| CHANGELOG entry | done (0.8.0 section still headed "Unreleased") |
| Release tag good-news can pin | **open** — no `v0.8.0` tag yet |

## Why

good-news reads email newsletters from a personal Gmail account. It only looks at mail that carries an
*ingest label* (`gn/ingest`), so a person opts mail in and the rest of the mailbox is never read
(`pipeline/src/goodnews/ingest/email.py` in good-news). Today there are three gaps:

1. **Nothing in iobox can create the Gmail filter that applies the label.** The person has to build it in
   the Gmail web UI by hand. iobox can create labels and modify message labels (standard mode), but has
   no filter API.
2. **Incremental sync can't see a label added after a message arrives.** `get_new_messages`
   (`providers/google/_search.py`) asks `users.history.list` for `historyTypes=["messageAdded"]` only.
   A message labelled by hand, or by a filter run after the fact, is never reported. This is the
   existing upstream issue 5.
3. **Signing in needs a browser on the same machine.** The person works over SSH and remote sessions
   (on kimchi, into brisket). `iobox space login` can't finish an OAuth consent on a headless host.
   Copying `~/.iobox/tokens` between machines is blocked by the person's guardrails, and it should be:
   tokens are secrets.

## Requirements

### R1. Gmail filters: create, list, delete, and test before you create

- **R1.1 SDK + provider:** `create_filter(criteria, action)`, `list_filters()` and `delete_filter(id)` on
  the Google email provider (`users.settings.filters`). Outlook can return "not supported" (inbox rules
  are a later item).
  - Criteria: `from`, `to`, `subject`, `query` (Gmail search syntax), `has_attachment`.
  - Action: `add_label` (a name, created if missing), `remove_inbox` (skip the inbox),
    `mark_read`, `never_spam`.
- **R1.2 Scope:** filters need `https://www.googleapis.com/auth/gmail.settings.basic`. Add it to
  **standard** mode only (`modes.py`), not readonly. Existing standard tokens without it should get a
  clear "re-consent needed for filters" error, not a crash. Re-consent shouldn't drop other scopes.
- **R1.3 Test a filter before creating it:** `preview_filter(criteria, days=90)` runs the equivalent
  search and returns counts by sender, with sample subjects and dates (metadata only, no bodies). It
  needs no new scope and works in readonly mode. This is how a person (or agent) checks a query catches
  every newsletter and nothing personal.
- **R1.4 Backfill:** Gmail filters only act on new mail. `create_filter(..., apply_to_existing=True)`
  also adds the label to current matches (`batchModify`, bounded by `days`), and reports the count.
- **R1.5 Surfaces:** MCP tools (`preview_filter`, `list_filters`, `create_filter`, `delete_filter`),
  gated by mode like the other write tools (preview and list in readonly; create and delete in
  standard). CLI: `iobox email filters {preview,list,create,delete}`. Docs under `docs/content/`.
- **R1.6 Idempotent:** creating a filter identical to an existing one returns the existing filter, not a
  duplicate.

### R2. Report label additions in incremental sync (issue 5)

- `get_new_messages` (or a sibling) accepts `history_types`, defaulting to the current `["messageAdded"]`
  so nothing changes for existing callers, and supports `"labelAdded"`. With a `label_id` it returns only
  messages that gained that label.
- Expose it in the SDK/MCP surface good-news uses for polling, so a consumer can poll "messages that
  gained label X since historyId H".
- Handle history expiry the same way as now (return None, caller falls back to a search).

### R3. Sign in from a headless machine

- `iobox space login` must work when the host has no browser and the person is on another machine:
  - a device or console flow: print a URL, the person opens it anywhere, and pastes back a code or the
    redirect URL; or
  - a loopback flow on a fixed port that the person reaches over Tailscale or an SSH tunnel, with the
    exact `ssh -L` line printed.
- No token ever travels between machines; each machine gets its own consent.
- Check (no change expected unless it fails): a machine with only `token_standard.json` for an account,
  running `--mode readonly`, should use it, since its scopes imply readonly. good-news saw
  `check_auth` look only for `tokens/default/token_readonly.json`. Confirm and fix if needed.

## Acceptance

- Unit tests with a mocked Gmail service for every new provider function, mode gating and scope errors.
- `make check` (or iobox's own pre-commit check) is green.
- A manual run on a real account. Pass criteria for each step:
  1. `iobox email filters preview --from "@public.digital"` lists matching senders and counts, with no
     body content in the output.
  2. `create` with a test label and `apply_to_existing` labels the matches.
  3. `list` shows the filter.
  4. `delete` removes it.
  5. A `labelAdded` poll reports a message labelled by hand after it arrived.
- `iobox space login` completes on a host reached only over SSH.
- CHANGELOG entry; version bump per the version policy. good-news pins iobox, so tag a release it can
  pin.

## How good-news will use it (for context, not to build here)

1. `preview_filter` per candidate newsletter (DTA, Digital NSW, Public Digital, Apolitical, Ada Lovelace,
   OECD OPSI, GovInsider, The Batch, TLDR AI, Nesta) shows which ones the person already receives and
   their exact senders.
2. One `create_filter(from=(a OR b ...), add_label="gn/ingest", apply_to_existing=True)`.
3. The good-news email adapter polls by label (and by `labelAdded` once R2 lands).

Out of scope here: any change in good-news (it treats iobox as a pinned, read-only dependency), Outlook
rules, and sending mail.
