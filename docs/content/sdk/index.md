# Python SDK

Everything the CLI and MCP server do is built on a Python package you can import directly. Use it to build your own agents, scheduled jobs, or data pipelines over email, calendar, and files — without writing a separate integration for each provider.

!!! note "Pre-1.0 API"
    iobox is below 1.0. The modules documented here are stable in practice, but names may still change between minor versions. Pin your version.

## When to use the SDK

| Use the SDK when… | Use something else when… |
|---|---|
| You're writing Python and want typed, in-process access | You want an AI assistant to use iobox → [MCP server](../mcp/index.md) |
| You need to post-process results (filter, join, summarise, embed) | You just want files on disk → [CLI](../cli/email.md#save) `email save` |
| You're building an agent with your own tool definitions | You're scripting from shell → [CLI](../cli/index.md) |

## Layers

```mermaid
flowchart TB
    W["iobox.workspace.Workspace<br/>fan-out across slots"] --> E["EmailProvider<br/>GmailProvider · OutlookProvider"]
    W --> C["CalendarProvider<br/>GoogleCalendarProvider · OutlookCalendarProvider"]
    W --> F["FileProvider<br/>GoogleDriveProvider · OneDriveProvider"]
    P["iobox.processing<br/>Markdown · summaries · embeddings"] -.-> W
```

| Module | Use it for |
|---|---|
| [`iobox.workspace`](workspace.md) | Load a configured workspace and query every account at once |
| [`iobox.providers`](providers.md) | Talk to a single provider directly; implement your own |
| [`iobox.providers.base`](types.md) | Resource types (`Email`, `Event`, `File`) and query types |
| [`iobox.processing`](processing.md) | Markdown export, Claude summaries, semantic search |
| `iobox.space_config` | Read and write workspace TOML configs |

## Install

```bash
pip install iobox                  # Google
pip install 'iobox[outlook]'       # + Microsoft 365
pip install 'iobox[ai,semantic]'   # + summaries and embeddings
```

## First script

Configure a workspace with the CLI first ([Quick Start](../get-started/quickstart.md)) — the SDK reuses its config and tokens.

```python
from iobox.workspace import load_workspace

ws = load_workspace()          # the active workspace; load_workspace("work") for another

for r in ws.search("invoice", max_results_per_type=5):
    print(r["resource_type"], r["provider_id"], r["created_at"], r["title"])
```

`load_workspace` builds providers lazily — no network calls or OAuth happen until the first query. It raises `NoWorkspaceError` if no workspace is active and `WorkspaceLoadError` if the named one is missing or invalid (both are `ValueError` subclasses).

## Authentication in code

The SDK never needs to open a browser if tokens already exist. Run `iobox space add …` once interactively; after that, scripts, cron jobs, and agents can load the workspace headlessly. Tokens refresh automatically.

If a token is missing, the first API call starts an interactive OAuth flow. In unattended environments, turn that off so a missing token fails fast instead:

```python
from iobox.auth_policy import set_interactive_auth

set_interactive_auth(False)    # missing/invalid tokens raise InteractiveAuthRequired
```

The CLI and MCP server do this themselves; only `iobox space add` / `space login` sign in.

To sign in from code on a machine without a local browser, pass `ConsentOptions` — the same options as `--no-browser` / `--port` on the CLI:

```python
from iobox.auth_policy import ConsentOptions, set_interactive_auth

set_interactive_auth(True, ConsentOptions(no_browser=True))   # print the URL; paste back the redirect (Google) or enter a device code (Microsoft)
set_interactive_auth(True, ConsentOptions(port=8765))         # Google: catch the redirect on a fixed port you forward with ssh -L
```

Unlike the CLI, the SDK does not switch to `no_browser` automatically in an SSH session (`iobox.auth_policy.in_remote_session()` tells you if you're in one). For Microsoft, the device-code flow is chosen when the `MicrosoftAuth` is built (`MicrosoftAuth(..., device_code=True)`); without it, iobox prints the sign-in URL and asks you to paste back the URL you were redirected to.

## Next

- [Workspace](workspace.md) — the fan-out API
- [Providers](providers.md) — single-provider access and writes
- [Types](types.md) — what comes back
- [Processing](processing.md) — Markdown, summaries, embeddings
