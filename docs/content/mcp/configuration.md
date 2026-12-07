# Configuration

The MCP server is configured entirely through environment variables set in your host's MCP config.

## Config file locations (Claude Desktop)

| OS | Path |
|---|---|
| macOS | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Windows | `%APPDATA%\Claude\claude_desktop_config.json` |

Always restart Claude Desktop fully after editing.

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `IOBOX_MODE` | `standard` | Which tools are registered: `readonly`, `standard`, or `dangerous`. Any other value stops the server at startup |
| `IOBOX_HOME` | `~/.iobox` | Workspace configs, tokens, and the Google OAuth client |
| `IOBOX_GOOGLE_CLIENT_SECRETS` | `$IOBOX_HOME/credentials.json` | Google OAuth client file. Only sign-in (`iobox space add/login`) reads it; tools refuse any path pointing at it |
| `OUTLOOK_CLIENT_ID` | — | Required for Microsoft 365 accounts |
| `OUTLOOK_CLIENT_SECRET` | — | Only for a confidential-client app registration |
| `OUTLOOK_TENANT_ID` | `common` | Microsoft 365 tenant |
| `IOBOX_MCP_ROOT` | `~/iobox` | The only directory MCP tools may read from or write to (see below) |

The server also loads a `.env` file from its working directory (or the nearest parent), so these can live there instead of in the host config. If you set `IOBOX_HOME` for the CLI, set the same value for the server.

## File access root

Every filesystem path a tool accepts — `output_dir` on the save tools, `output_path` on `download_email_attachment` and `download_file`, `attachments` on `send_email` and `create_draft`, and `local_path` on `upload_file` — is confined to `IOBOX_MCP_ROOT` (default `~/iobox`, created on first use):

- Relative paths resolve under the root; `output_dir` defaults to the root itself.
- Absolute paths are accepted only if they resolve inside the root. Symlinks are resolved first, so a link inside the root can't point outside it.
- Anything under `IOBOX_HOME` (tokens and configs) and the Google OAuth client file are always refused, even if the root contains them.
- `download_email_attachment` and `download_file` never overwrite an existing file; they return an error so the assistant can pick another name.

A refused path comes back as `{"error": "..."}`. To let the assistant attach or upload a file, put it inside the root first.

!!! warning "Set `IOBOX_MODE` explicitly"
    If `IOBOX_MODE` is unset, the server starts in `standard` mode, which includes drafts, label changes, calendar writes, and file uploads. For a read-only assistant, set `IOBOX_MODE=readonly`.

## Access modes

`IOBOX_MODE` controls which tools are registered. A tool that isn't registered doesn't exist as far as the assistant is concerned. Modes are additive.

| Mode | Adds | Tools |
|---|---|---|
| `readonly` | Reads and saves to local disk | `search_emails`, `get_email`, `get_emails`, `save_email`, `save_thread`, `save_emails_by_query`, `download_email_attachment`, `list_drafts`, `list_labels`, `poll_emails`, `preview_filter`, `list_filters`, `search_workspace`, `semantic_search_workspace`, `list_events`, `get_event`, `save_event`, `list_files`, `get_file`, `get_file_content`, `save_file`, `download_file`, `list_workspaces`, `list_provider_slots`, `auth_status` |
| `standard` | Reversible writes: drafts (create and delete only), labels, Gmail filters, untrash, calendar and file writes, switching workspace | `create_draft`, `delete_draft`, `create_label`, `modify_labels`, `batch_modify_labels`, `untrash_email`, `create_filter`, `delete_filter`, `create_event`, `update_event`, `rsvp_event`, `upload_file`, `create_folder`, `set_active_workspace` |
| `dangerous` | Outbound mail (including sending drafts) and deletion | `send_email`, `send_draft`, `forward_email`, `batch_forward_emails`, `trash_email`, `batch_trash_emails`, `delete_event`, `delete_file` |

`standard` can create drafts but not send them — `send_draft` is in `dangerous`, so no `standard` tool sends mail.

**Account modes apply too.** Each account in the workspace has its own mode (`iobox space add --mode …`, changed with `iobox space mode`). A registered tool still refuses to act on an account whose mode is lower than the tool's, with an error such as:

```text
'you-gmail' is a standard account, but send_email needs dangerous. Run `iobox space mode google-yougmailcom dangerous` to allow it.
```

So to let an assistant send mail, run the server with `IOBOX_MODE=dangerous` **and** give the sending account `dangerous`. See [access modes](../get-started/concepts.md#access-modes).

The allowlists live in `src/iobox/modes.py`.

## Examples

### Read-only assistant

```json
{
  "mcpServers": {
    "iobox": {
      "command": "/full/path/to/iobox-mcp",
      "env": { "IOBOX_MODE": "readonly" }
    }
  }
}
```

### Assistant that can draft and organise

```json
{
  "mcpServers": {
    "iobox": {
      "command": "/full/path/to/iobox-mcp",
      "env": { "IOBOX_MODE": "standard" }
    }
  }
}
```

### With Microsoft 365

```json
{
  "mcpServers": {
    "iobox": {
      "command": "/full/path/to/iobox-mcp",
      "env": {
        "IOBOX_MODE": "readonly",
        "OUTLOOK_CLIENT_ID": "00000000-0000-0000-0000-000000000000",
        "OUTLOOK_TENANT_ID": "common"
      }
    }
  }
}
```

### Separate servers per access level

Run a read-only server for everyday use and a `dangerous` one that you enable only when needed:

```json
{
  "mcpServers": {
    "iobox": {
      "command": "/full/path/to/iobox-mcp",
      "env": { "IOBOX_MODE": "readonly" }
    },
    "iobox-write": {
      "command": "/full/path/to/iobox-mcp",
      "env": { "IOBOX_MODE": "dangerous" }
    }
  }
}
```

## Without a workspace

Every tool except `list_workspaces` and `set_active_workspace` needs a workspace. If there is no `workspace` argument and no active workspace, those tools return an error telling you to run `iobox space create NAME` and `iobox space add …`; there is no single-account fallback. Likewise, a `workspace` argument that names a missing workspace, or a workspace with no accounts of the kind a tool needs, is reported as `{"error": ...}`.

## Sign-in

The server never opens a browser. To sign in on a machine you reach over SSH, see [signing in over SSH](../cli/space.md#signing-in-over-ssh). It uses the tokens saved by `iobox space add` / `iobox space login`; an account that isn't signed in, or whose token no longer works, makes its tools return an error telling you to run `iobox space login` in a terminal. The server loads the workspace and its tokens on every call, so new accounts and fresh sign-ins are picked up without restarting the host.
