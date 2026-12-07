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

Your browser opens for consent (on a machine without one, see [Signing in over SSH](#signing-in-over-ssh-or-without-a-browser)). After you approve, iobox checks that the account you signed in with matches the email you passed — a mismatch is rejected and the token discarded. Only `space add` and `space login` sign in; afterwards every command and the MCP server use the saved token.

Choose services and a mode up front:

| Flag | Enables | `readonly` scope | `standard` / `dangerous` scopes |
|---|---|---|---|
| `--email` | Gmail | `gmail.readonly` | `gmail.modify`, `gmail.compose`, `gmail.settings.basic` |
| `--calendar` | Google Calendar | `calendar.readonly` | `calendar` |
| `--drive` | Google Drive | `drive.readonly` | `drive` |

| Mode flag | Allows |
|---|---|
| `--read` (same as `--mode readonly`) | Search, read, and save only |
| `--mode standard` *(default)* | + drafts, labels, untrash, Gmail filters, calendar writes, uploads |
| `--mode dangerous` | + sending mail, forwarding, trashing, deleting events and files |

`gmail.settings.basic` (creating and deleting Gmail filters) is requested at sign-in but not required to use a saved token, so accounts signed in before iobox 0.8 keep working. `email filters create|delete` stop with *"Re-consent needed for filters"* until you run `iobox space login ACCOUNT` once.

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
| `iobox space login N` | Sign in again to account `N` (by number, id, slug, or email); also requests any scope the saved token lacks |
| `iobox space logout N` | Delete the saved token, keep the account in the workspace |
| `iobox space mode N MODE` | Change what iobox may do with the account |
| `iobox space remove N` | Remove the account from the workspace |

Read-only and read-write tokens are stored separately (`token_readonly.json`, `token_standard.json`), so switching modes never destroys an existing token. A broader token is accepted for a `readonly` account. `standard` and `dangerous` share `token_standard.json`.

If a token expires or is revoked, commands fail with a message to run `iobox space login N`.

Every Google sign-in asks for consent (`prompt=consent`), so it always returns a refresh token.

## Signing in over SSH or without a browser

`space add` and `space login` take two options for machines where a browser can't reach iobox's local redirect:

| Option | How it works |
|---|---|
| `--no-browser` | iobox prints the sign-in URL. Open it in a browser on any machine and sign in; Google then redirects to `http://localhost:8085/…`, which fails to load. Copy the full address from the address bar and paste it back at the `Redirected URL:` prompt. |
| `--port N` | iobox waits for the redirect on `localhost:N` (1024–65535) and prints the `ssh -N -L N:localhost:N HOST` command to forward that port from the machine with the browser. |

```bash
iobox space login you@gmail.com --no-browser
iobox space login you@gmail.com --port 8765
```

Inside an SSH session (`SSH_CONNECTION` or `SSH_TTY` set), `--no-browser` is the default unless you pass `--port`.

## Alternatives not supported

- **Service accounts / domain-wide delegation** — Workspace-only and requires a super-admin; not currently supported.
- **IMAP with app passwords** — legacy and being phased out by Google; iobox uses the APIs only.

## Next

[Quick Start](quickstart.md) · [Connect Microsoft 365](connect-microsoft.md)
