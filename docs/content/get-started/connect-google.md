# Connect Google

iobox talks to Gmail, Google Calendar, and Google Drive through Google's official APIs using OAuth 2.0. You create your own OAuth client once; your data never passes through any third-party server.

## 1. Create an OAuth client

1. Open the [Google Cloud Console](https://console.cloud.google.com/) and create (or select) a project.
2. Under **APIs & Services → Library**, enable the APIs you'll use:
    - **Gmail API**
    - **Google Calendar API**
    - **Google Drive API**
3. Under **APIs & Services → OAuth consent screen**, configure the app:
    - **Personal Gmail:** choose *External*, then set **Publishing status** to **In production**. In *Testing* mode, refresh tokens expire after 7 days and you'll be re-authenticating weekly.
    - **Google Workspace (one domain):** choose *Internal* — no verification needed.
4. Under **APIs & Services → Credentials**, click **Create credentials → OAuth client ID** and choose **Desktop app**.
5. Download the JSON file and save it as `~/.iobox/credentials.json`.

```bash
mkdir -p ~/.iobox
mv ~/Downloads/client_secret_*.json ~/.iobox/credentials.json
```

To keep it somewhere else, set `IOBOX_GOOGLE_CLIENT_SECRETS` to its path (in your shell, a `.env` file, or the MCP server's `env`). If you set `IOBOX_HOME`, the default location moves with it (`$IOBOX_HOME/credentials.json`).

!!! note "\"Google hasn't verified this app\""
    Because the Gmail scopes are sensitive, Google shows an unverified-app warning for personal OAuth clients. It's your own app — click **Advanced → Go to *project name*** to continue.

## 2. Add the account to a workspace

```bash
iobox space create personal
iobox space add google you@gmail.com --email --calendar --drive --read
```

Your browser opens for consent. After you approve, iobox checks that the account you signed in with matches the email you passed — a mismatch is rejected and the token discarded. This is the only time iobox opens a browser; afterwards every command and the MCP server use the saved token.

Choose services and a mode up front:

| Flag | Enables | `readonly` scope | `standard` / `dangerous` scopes |
|---|---|---|---|
| `--email` | Gmail | `gmail.readonly` | `gmail.modify`, `gmail.compose` |
| `--calendar` | Google Calendar | `calendar.readonly` | `calendar` |
| `--drive` | Google Drive | `drive.readonly` | `drive` |

| Mode flag | Allows |
|---|---|
| `--read` (same as `--mode readonly`) | Search, read, and save only |
| `--mode standard` *(default)* | + drafts, labels, untrash, calendar writes, uploads |
| `--mode dangerous` | + sending mail, forwarding, trashing, deleting events and files |

Change the mode later with `iobox space mode`:

```bash
iobox space mode you-gmail dangerous   # allow sending from this account
iobox space mode you-gmail readonly    # lock it down again
```

Moving between `readonly` and `standard`/`dangerous` needs different scopes, so iobox asks you to run `iobox space login` afterwards. Sending mail also needs `--mode dangerous` (or `IOBOX_MODE=dangerous`) on the command or MCP server — see [access modes](concepts.md#access-modes).

!!! note "Adding a service later"
    An account's services are fixed when it is added. To add one (say `--drive`), remove the account and add it again with the full set of flags. iobox notices the saved token doesn't cover the new scopes and asks for consent again:

    ```bash
    iobox space remove 1 --yes
    iobox space add google you@gmail.com --email --calendar --drive --read
    ```

## 3. Check it worked

```bash
iobox space status
```

```
Space: personal (active)

#  Account               Slot       Scopes                Mode      Status
-  --------------------  ---------  --------------------  --------  ---------
1  google:you@gmail.com  you-gmail  email,calendar,drive  readonly  signed in
```

Add more accounts the same way — each gets its own token under `~/.iobox/tokens/ACCOUNT/`.

## Token management

| Command | Effect |
|---|---|
| `iobox space login N` | Sign in again to account `N` (by number, id, or slug) |
| `iobox space logout N` | Delete the saved token, keep the account in the workspace |
| `iobox space mode N MODE` | Change what iobox may do with the account |
| `iobox space remove N` | Remove the account from the workspace |

Read-only and read-write tokens are stored separately (`token_readonly.json`, `token_standard.json`), so switching modes never destroys an existing token. A broader token is accepted for a `readonly` account. `standard` and `dangerous` share `token_standard.json`.

If a token expires or is revoked, commands fail with a message to run `iobox space login N`.

## Alternatives not supported

- **Service accounts / domain-wide delegation** — Workspace-only and requires a super-admin; not currently supported.
- **IMAP with app passwords** — legacy and being phased out by Google; iobox uses the APIs only.

## Next

[Quick Start](quickstart.md) · [Connect Microsoft 365](connect-microsoft.md)
