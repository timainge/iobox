# Rationalise on the workspace model

Status: implemented and merged to `main`; shipped in 0.8.0 (2026-11-21). Decisions: `email` group, keep `--provider`, keep the global mode as a ceiling, no deprecation window.

Deviations from the plan below:
- No `paths.py` / `auth/common.py`: `space_config` already owned the home paths, so `IOBOX_HOME`, the client-secrets path and the token-file list live there; tier mapping is `modes.tier_for_mode`; O365 token files reuse `token_store`'s private-file helpers.
- Email providers take no `mode=`: account modes are checked before any provider call (`ProviderSlot.require_mode`, using the CLI/MCP mode tables), which covers every provider uniformly.
- Added `iobox space mode REF MODE` (changing standard ↔ dangerous needs no new sign-in) and made `space add`/`space login` the only commands that sign in — a live run showed a normal command opening three consent flows at once and saving tokens under the wrong account.

## Problem

Iobox runs two setups side by side:

| | Legacy single-account | Workspace |
|---|---|---|
| Root | `$CREDENTIALS_DIR`, default **cwd** (captured at import) | `~/.iobox` (hard-coded) |
| Account | `IOBOX_ACCOUNT` / `--account`, default `"default"` | service entry's email address |
| Provider choice | `IOBOX_PROVIDER` / global `--provider` (`gmail`/`outlook`) | slots in the space config |
| Mode | global `--mode` / `IOBOX_MODE` | per-entry `mode` in TOML **and** the global gate |
| Auth code | module functions in `google/auth.py:252-578`, `get_outlook_account` | `GoogleAuth`, `MicrosoftAuth` |
| CLI | `search save forward send draft-* label trash auth-status` | `space events files workspace` |
| MCP | fallback when no workspace exists (4 places) | everything else |

They don't share anything. **Email exists only on the legacy path in the CLI**, and **calendar/files only on the workspace path**. The quickstart covers the gap by telling users to `export CREDENTIALS_DIR=~/.iobox IOBOX_ACCOUNT=you@gmail.com` (`docs/content/get-started/quickstart.md`, step 4).

Effects of the split:
- Users sign in twice and keep two token stores.
- `auth-status` reports "not signed in" when the user is signed in to a workspace.
- `GMAIL_TOKEN_FILE` leaks into `GoogleAuth`, so every workspace Google slot loads the same token file whatever its account (`google/auth.py:151-164`).
- The MCP path-safety deny list has to cover cwd-relative token paths (`mcp_server.py:251`).
- Tests leak into the real `~/.iobox` (the empty `tokens/user@example.com/` comes from commit `d0c0906`).

## Target model

**One workspace model, one root, one auth path.**
- Every command and tool acts on a space: the active one, or `-w/--space NAME`.
- Every provider is built by `Workspace.from_config` with an injected auth object.
- `~/.iobox` is the only state directory (overridable with `IOBOX_HOME`).
- Slots are chosen with `--provider SLOT` (CLI) or `provider=` (MCP). Now that the global `--provider` is gone, that name is free to mean only "slot".
- There is one name per concept, one option spelling per concept, and one mode rule.

### CLI shape (target)

```
iobox space   create|list|use|status|add|login|logout|remove
iobox email   search|get|save|send|forward|label|trash|untrash
iobox email draft  create|list|send|delete
iobox events  list|get|save|create|delete|rsvp
iobox files   list|get|save|upload|delete|mkdir
iobox search  QUERY [--types email,event,file]      # cross-type, = MCP search_workspace
iobox version
```

Global options: `--space/-w`, `--mode`, `--version`. Removed: global `--provider`, `--account`, the `workspace` group (folded into `space`), `auth-status` (replaced by `space status`).

**Option conventions**, applied everywhere:

| Concept | Spelling |
|---|---|
| result cap | `-n/--max` |
| date window | `--after/--before` (YYYY-MM-DD; also accept YYYY/MM/DD), `-d/--days` |
| output dir | `-o/--output` |
| resource IDs | positional argument |
| skip confirm | `-y/--yes` on every destructive or batch op |
| slot | `--provider SLOT` |

Other rules:
- Single-item operations with no `--provider`: use the only slot of that type if there is just one. If there are several, fail and list them; don't silently pick the first one, as happens today in `cli.py` `_find_*_slot` and in the MCP non-fan-out tools.
- List and search fan out across all slots, with per-slot errors reported, not raised.

### MCP surface (target)

- Drop `gmail` from the 11 provider-neutral names:
  - `search_gmail` → `search_emails`
  - `list_gmail_drafts`/`create_gmail_draft`/`send_gmail_draft`/`delete_gmail_draft` → `*_draft(s)`
  - `forward_gmail` → `forward_email`
  - `batch_forward_gmail` → `batch_forward_emails`
  - `trash_gmail`/`untrash_gmail`/`batch_trash_gmail` → `trash_email`/`untrash_email`/`batch_trash_emails`
  - `batch_modify_gmail_labels` → `batch_modify_labels`
- Merge `check_auth` + `workspace_auth_status` → `auth_status` (cached by default, `live=true` to probe).
- Merge `get_active_workspace` into `list_workspaces` (it already returns `active`).
- Tier fixes:
  - `delete_file` → dangerous, to match `delete_event` and `trash_email`.
  - `untrash_email` → standard; it's a recovery action.
- Uniform behaviour:
  - Every tool catches provider errors into `{"error": …}`.
  - An unknown slot is a `ToolInputError`, not a bare `ValueError` (pinned today by `test_send_email_unknown_provider_raises`).
  - All batch tools accept the same date params.

### Mode (one rule)

Effective mode = **min(global ceiling, slot grant)**.
- **Global** `--mode`/`IOBOX_MODE` decides which commands and tools exist. This is unchanged.
- **The slot's** `mode` decides its token scopes and what that slot may do.
- Check this up front in the dispatch layer and give a clear message ("`work-gmail` is readonly; re-add with `--mode standard`"), instead of the provider refusing it or the API returning 403.
- Email providers get `mode=` too; they currently rely on token scopes alone.
- `space add` takes `--mode readonly|standard|dangerous`, with `--read` kept as an alias for readonly. Today `dangerous` can't be created through the CLI.

### Code structure (target)

```
src/iobox/
  paths.py            # IOBOX_HOME (env override), token/credentials/index paths — single source
  auth/common.py      # tier mapping, private-file writes, scope-coverage helpers (one copy each)
  providers/…         # auth= required in all six constructors; no module-global fallbacks
  workspace.py        # + slot(kind, name) resolver with typed errors; from_config defaults to paths.IOBOX_HOME
  space_config.py     # token paths come from paths.py / auth classes, not inlined
  cli/                # package: __init__ (root app), space.py, email.py, events.py, files.py, _common.py
  mcp/                # package: server.py, registry.py, confine.py, tools/{email,calendar,files,workspace}.py
```

These go away completely:
- `accounts.py` and `providers/__init__.get_provider` with its `_PROVIDERS`.
- The legacy half of `google/auth.py` (`get_gmail_service`, `_get_service_legacy`, `_refresh_or_reauthorise`, `check_auth_status`, the import-time constants, `_active_mode`, the `token.json` migration, and the dead `get_gmail_credentials`/`get_authenticated_service`).
- In `o365/auth.py`: the import-time constants, `_get_config`, `get_outlook_account`, `check_outlook_auth_status`, `OUTLOOK_SCOPES`.
- The `CREDENTIALS_DIR` entries in `mcp_server._denied_paths`.
- `load_dotenv()` at import in the auth modules; if it's wanted at all, call it once in the CLI and MCP entry points.

Duplicates that collapse into one shared copy each (cli ↔ mcp):
- `_email_data_to_dict` moves to `processing/`.
- `_get_workspace`, `_find_*_slot`, `_require_known_slot`/`_unknown_slot_error`, `_warn_slot_errors`/`_with_slot_errors` move to `workspace.py`.
- Date parsing (three variants) moves to `utils.parse_date_range`.
- The send/draft body validation in `cli.py` (two copies) becomes one.
- The batch "search, then act per message" loop (`forward`/`label`/`trash`) becomes one.
- The four tier mappers become one, in `auth/common.py`.

### Environment variables (target)

| Var | Fate |
|---|---|
| `IOBOX_HOME` | **new**: overrides `~/.iobox` (also makes tests easy to isolate) |
| `IOBOX_MODE`, `IOBOX_MCP_ROOT`, `OUTLOOK_CLIENT_ID/_SECRET/_TENANT_ID` | keep |
| `IOBOX_GOOGLE_CLIENT_SECRETS` | **new**: replaces `GOOGLE_APPLICATION_CREDENTIALS`. That name is Google's ADC variable for *service-account* keys, so anyone with gcloud ADC set gets the wrong file read as an OAuth client. Default `~/.iobox/credentials.json`. |
| `CREDENTIALS_DIR`, `IOBOX_ACCOUNT`, `IOBOX_PROVIDER`, `GMAIL_TOKEN_FILE`, `GOOGLE_APPLICATION_CREDENTIALS` | removed (deprecated first, see phases) |

## Phases

There's no deprecation window: redundant code is removed outright, with no hidden aliases, no legacy fallback and no env-var warnings. Each phase keeps `make check` green.

### Phase 0: safety net and live bugs (0.7.1)
1. Add an autouse fixture in `tests/conftest.py` that sets `HOME=tmp_path`, patches the `space_config` constants, and clears `CREDENTIALS_DIR`, `GMAIL_TOKEN_FILE`, `IOBOX_ACCOUNT` and `IOBOX_PROVIDER`. Add a guard test asserting nothing is created under the real home dir. Fix the fragile `from_config()` calls with no `credentials_dir` (`test_mcp_server.py:1813`, `test_workspace.py:705-813`).
2. Make an unknown MCP slot a `ToolInputError`.
3. Fix the docs facts: CLAUDE.md (`get_microsoft_scopes` lives in `o365/auth.py`), the stale mypy override module names in `pyproject.toml`, and the "Gmail to Markdown converter" help text.

(The `GMAIL_TOKEN_FILE` leak and the `check_outlook_auth_status` mode bug disappear with the code in phase 1, so neither gets a separate fix.)

### Phase 1: workspace-only (0.8.0, breaking)
1. **Paths:** add `paths.py` with `IOBOX_HOME` (env override). Every `~/.iobox` reference reads it; `GoogleAuth`/`MicrosoftAuth`/`from_config` default to it. Client secrets come from `IOBOX_GOOGLE_CLIENT_SECRETS`, default `$IOBOX_HOME/credentials.json`.
2. **Delete legacy:** everything in the "go away" list above. Remove `CREDENTIALS_DIR`, `IOBOX_ACCOUNT`, `IOBOX_PROVIDER`, `GMAIL_TOKEN_FILE` and `GOOGLE_APPLICATION_CREDENTIALS`. `auth=` becomes required in all six provider constructors. Drop the redundant `account_email`/`credentials_dir` args in `from_config`.
3. **Workspace core:** add `slot(kind, name)` with typed errors (`NoWorkspace`, `UnknownSlot`, `AmbiguousSlot`, `NoSlotOfKind`) and fan-out helpers for batch ops. Move the shared cli/mcp helpers here.
4. **CLI:** split into the `cli/` package. Add the `email` group and top-level cross-type `search`; apply the option conventions to `events`/`files`. Fold `workspace` into `space`. Remove `auth-status`, the top-level email commands and the global `--provider`/`--account`. With no space configured, give one clear error: "no workspace; run `iobox space create`".
5. **Mode:** an up-front min(global, slot) check in dispatch, `mode=` passed to the email providers, and `space add --mode`.
6. **MCP:**
   - Split into the `mcp/` package.
   - Rename tools, merge the auth tools, apply the tier fixes.
   - Shared slot resolution and uniform error wrapping.
   - Remove the legacy fallback and the `CREDENTIALS_DIR` deny entries.
7. **Tests:** delete the tests for removed code (`test_auth.py` legacy cases, legacy-fallback MCP tests, `accounts`) and rewrite the CLI tests for the new shape. Live tests (`tests/live/`) drive a space under `IOBOX_HOME` (e.g. `~/kimchi.iobox`).
8. **Docs:** remove the quickstart's step 4 workaround, restructure `docs/content/cli/` per group, rewrite `.env.example`, update CLAUDE.md and README. The CHANGELOG gets migration tables: env vars, old→new CLI commands, old→new MCP tools, plus manual steps for legacy token users (move `credentials.json` to `~/.iobox`, then `iobox space create` + `space add`).

Phase 1 is large; land it as a series of commits on one branch (paths → delete legacy → workspace core → CLI → MCP → docs), so each step is reviewable and green.

## Housekeeping outside the repo

- `~/.iobox/tokens/user@example.com/` (empty) is a test leftover from `d0c0906`. Delete it after phase 0's isolation fixture lands.
