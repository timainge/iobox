# Connect Microsoft 365

iobox connects to Outlook mail, Outlook Calendar, and OneDrive through Microsoft Graph, using the [`O365`](https://github.com/O365/python-o365) library.

!!! warning "Experimental"
    The Microsoft 365 providers are implemented and unit-tested but have not yet been tested end-to-end against a real tenant. Please [report issues](https://github.com/timainge/iobox/issues).

## 1. Install the extra

```bash
pip install 'iobox[outlook]'
```

## 2. Register an app in Entra ID

1. Open the [Microsoft Entra admin center](https://entra.microsoft.com/) → **App registrations → New registration**.
2. **Supported account types:** pick the option that matches your accounts (single tenant for one organisation; *any organisational directory and personal Microsoft accounts* for the broadest reach).
3. **Redirect URI:** platform *Public client/native*, value `https://login.microsoftonline.com/common/oauth2/nativeclient`.
    Then, under **Authentication → Advanced settings**, set **Allow public client flows** to **Yes** — iobox signs in as a public client (no client secret), which this setting enables, and device-code sign-in needs it too.
4. Under **API permissions → Add a permission → Microsoft Graph → Delegated permissions**, add what you need:

    | Scope | Read-only | Read-write |
    |---|---|---|
    | Mail | `Mail.Read` | `Mail.ReadWrite`, `Mail.Send` |
    | Calendar | `Calendars.Read` | `Calendars.ReadWrite` |
    | OneDrive | `Files.Read.All` | `Files.ReadWrite.All` |

5. Copy the **Application (client) ID** and, for a single-tenant app, the **Directory (tenant) ID**.

## 3. Configure environment

```bash
export OUTLOOK_CLIENT_ID=<application client ID>
export OUTLOOK_TENANT_ID=<tenant ID>    # or "common" (default)
```

If your app registration is a confidential client (it has a client secret), also set `OUTLOOK_CLIENT_SECRET`; without it iobox uses the public-client flow.

Put these in your shell profile, or in a `.env` file in the directory you run `iobox` from (the CLI and MCP server load it on start-up). For the MCP server, add them to the server's `env` block — see [MCP configuration](../mcp/configuration.md).

## 4. Add the account to a workspace

```bash
iobox space add o365 you@company.com --email --calendar --read
iobox space status
```

iobox prints a sign-in URL: open it in a browser, sign in, and paste back the address the browser ends up on (`https://login.microsoftonline.com/common/oauth2/nativeclient?code=…`). iobox then checks that the account that signed in is the one you passed. The token is stored at `~/.iobox/tokens/you@company.com/microsoft_token_readonly.txt` (`microsoft_token_standard.txt` for `standard` and `dangerous` accounts).

`--mode standard` (the default) or `--mode dangerous` requests the read-write permissions instead; change it later with `iobox space mode N MODE` and sign in again with `iobox space login N` when asked. Sending mail needs a `dangerous` account — see [access modes](concepts.md#access-modes).

### Signing in over SSH or without a browser

`--no-browser` on `space add` / `space login` uses the device-code flow instead: iobox prints a short code and a URL (`https://microsoft.com/devicelogin`); enter the code there from any device. It needs **Allow public client flows** (step 2) and always signs in as a public client, even if `OUTLOOK_CLIENT_SECRET` is set. Inside an SSH session it is the default. (`--port` only affects Google sign-ins.)

```bash
iobox space login corp@company.com --no-browser
```

!!! note
    `--drive` is not yet accepted for `o365` sessions in `space add`, even though the `OneDriveProvider` exists and can be used from the [SDK](../sdk/providers.md).

## Differences from Google

- **Outlook searches every folder** except Deleted Items and Junk (unless `--include-spam-trash`), the same as Gmail.
- **Message IDs are ImmutableIds**, so they stay stable when a message is moved between folders.
- **OneDrive deletion goes to the recycle bin**; `--permanent` deletes permanently (OneDrive for Business / SharePoint only).

See [Provider behaviour](../reference/providers.md) for the full list.

## Next

[Quick Start](quickstart.md)
