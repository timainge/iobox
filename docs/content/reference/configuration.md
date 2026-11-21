# Configuration

## Environment variables

The CLI and MCP server load a `.env` file from the working directory (or the nearest parent) if present. Variables already set in the environment win.

| Variable | Default | Used by | Purpose |
|---|---|---|---|
| `IOBOX_HOME` | `~/.iobox` | All | Workspace configs, tokens, semantic indexes, and the default Google OAuth client location |
| `IOBOX_GOOGLE_CLIENT_SECRETS` | `$IOBOX_HOME/credentials.json` | `iobox space add/login` (Google) | Path to the Google OAuth client file |
| `IOBOX_MODE` | `standard` | CLI, MCP | Highest access mode: `readonly`, `standard`, `dangerous` (CLI `--mode` overrides it) |
| `IOBOX_MCP_ROOT` | `~/iobox` | MCP server | Only directory MCP tools may read from or write to |
| `OUTLOOK_CLIENT_ID` | — | All (Microsoft 365) | Entra app client ID |
| `OUTLOOK_CLIENT_SECRET` | — | All (Microsoft 365) | Client secret, only for a confidential-client app; without it the public-client flow is used |
| `OUTLOOK_TENANT_ID` | `common` | All (Microsoft 365) | Entra tenant ID |
| `ANTHROPIC_API_KEY` | — | `processing.summarize` | Claude API key for summaries |
| `OPENAI_API_KEY` / `VOYAGE_API_KEY` | — | `processing.embed` | Embedding backend keys |

`CREDENTIALS_DIR`, `IOBOX_ACCOUNT`, `IOBOX_PROVIDER`, `GMAIL_TOKEN_FILE`, and `GOOGLE_APPLICATION_CREDENTIALS` were removed in 0.8 and are ignored — see [Migrating to 0.8](migrating-0.8.md#environment-variables).

## Files on disk

```
~/.iobox/                      # or $IOBOX_HOME
  active_space                 # name of the active workspace
  credentials.json             # Google OAuth client (or $IOBOX_GOOGLE_CLIENT_SECRETS)
  workspaces/
    NAME.toml                  # one per workspace
  tokens/
    ACCOUNT/
      token_readonly.json      # Google, read-only scopes
      token_standard.json      # Google, read-write scopes (standard and dangerous)
      microsoft_token_{tier}.txt  # Microsoft 365 (readonly / standard)
  indexes/                     # semantic search indexes
```

## Workspace TOML

```toml
[workspace]
name = "personal"

[[services]]
number = 1
id = "google-yougmailcom"
slug = "you-gmail"
service = "google"              # google | o365
account = "you@gmail.com"
scopes = ["email", "calendar", "drive"]
mode = "readonly"               # readonly | standard | dangerous

[[services]]
number = 2
id = "o365-corpcompanycom"
slug = "corp-company"
service = "o365"
account = "corp@company.com"
scopes = ["email", "calendar"]
mode = "standard"
```

Prefer `iobox space add` and `iobox space mode` over editing this file by hand, since adding a service also signs in. `slug` determines the [slot names](../get-started/concepts.md#slot); `mode` is the account's [access mode](../get-started/concepts.md#access-modes).
