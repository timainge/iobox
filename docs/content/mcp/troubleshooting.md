# Troubleshooting

## Confirm the server is running

1. Look for the **slider icon** (MCP indicator) at the bottom-right of the Claude Desktop input box.
2. Ask Claude: *"List my workspaces."* — should return your configured workspace and the active one.
3. Ask Claude: *"What's the auth status of each account? Check them live."* — calls `auth_status(live=True)` and returns per-slot OK/error.

## Reading logs

| OS | Log directory |
|---|---|
| macOS | `~/Library/Logs/Claude/` |
| Windows | `%APPDATA%\Claude\logs\` |

Two files matter:

- `mcp.log` — Claude Desktop's own MCP client log
- `mcp-server-iobox.log` — stdout/stderr of the `iobox-mcp` process

Tail both on macOS:

```bash
tail -n 20 -f ~/Library/Logs/Claude/mcp*.log
```

## Common failure modes

| Symptom | Cause | Fix |
|---|---|---|
| Slider icon missing | Claude Desktop didn't spawn the server | Check `mcp.log` for spawn errors; verify the `command` path (`which iobox-mcp`); ensure `pip install 'iobox[mcp]'` ran in the same Python that owns `iobox-mcp` |
| A tool you expected is missing | `IOBOX_MODE` doesn't include it (e.g. `send_email` needs `dangerous`) | Check `IOBOX_MODE` in the server's `env`; `auth_status` reports the mode and `available_write_ops` / `available_send_ops`. See [access modes](configuration.md#access-modes) |
| `"No active workspace. Run iobox space create NAME …"` | No workspace exists, or none is active | Run `iobox space create NAME` then `iobox space add google ...`; confirm with `iobox space list` |
| `"Workspace 'X' not found. Available: …"` / `"Could not load workspace 'X'"` | `workspace` argument misspelled, or the workspace TOML is invalid | Call `list_workspaces` for valid names; run `iobox space status` to check the config |
| `"Account '…' is not signed in, or its saved sign-in no longer works. Run iobox space login …"` | That account has never signed in, or its token expired or was revoked | Run `iobox space login N` in a terminal (see `iobox space status` for `N`), then retry — no restart needed |
| `"Workspace 'X' has several email accounts (a, b); choose one with provider/--provider."` | A single-item tool was called without `provider` and there is more than one account of that kind | Pass `provider=` — the `slot` from the search result being acted on, or a name from `list_provider_slots` |
| `"No email account 'X' in workspace. Available: …"` | `provider` doesn't match any slot of that kind | Use one of the names listed (calendar slots end in `-cal`, drive slots in `-drive`) |
| `"'X' is a standard account, but send_email needs dangerous. Run iobox space mode … dangerous to allow it."` | The account's own mode is lower than the tool needs | Run the suggested `iobox space mode REF MODE` in a terminal. Moving off `readonly` also needs `iobox space login REF` |
| `"Workspace 'X' has no calendar accounts configured."` | No account in the workspace has that service enabled | `iobox space remove N` and `iobox space add … --calendar` (or `--drive`) |
| `"... is outside the iobox MCP root"` | A path argument points outside `IOBOX_MCP_ROOT` | Use a path inside the root (default `~/iobox`), or change it — see [file access root](configuration.md#file-access-root) |
| Server keeps restarting | Crashing on startup — e.g. `IOBOX_MODE` isn't `readonly`, `standard` or `dangerous`, or the `mcp` extra isn't installed | Check `mcp-server-iobox.log` for the traceback |

## Sign-in can't run inside the host

Signing in (`iobox space add`, `iobox space login`) needs a browser handoff, which doesn't work from the spawned MCP subprocess. The server never tries: every tool uses saved tokens, and an account without a usable token returns an error telling you to run `iobox space login`. Run that in a normal terminal, then retry the request.

`auth_status` never starts a sign-in either; with `live=True` it only checks accounts that already have a saved token.

Upgrading from 0.7? Tool names changed — see [Migrating to 0.8](../reference/migrating-0.8.md#mcp-tools).
