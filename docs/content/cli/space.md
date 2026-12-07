# space

Manage workspaces ("spaces") and the accounts inside them.

A space is a named config at `~/.iobox/workspaces/NAME.toml` listing service sessions: one account plus the services enabled for it and its [mode](#mode). Every other command, the MCP server, and the SDK work on a space. See [Concepts](../get-started/concepts.md) for workspaces, slots, and access modes.

**Access mode:** `space` commands are allowed in every global `--mode`.

## Subcommands

| Command | Description |
|---|---|
| [`create`](#create) | Create a new space |
| [`list`](#list) | List all spaces |
| [`use`](#use) | Switch the active space |
| [`status`](#status) | Show accounts, slot names, modes, and sign-in state |
| [`add`](#add) | Add an account and sign in |
| [`mode`](#mode) | Change what iobox may do with an account |
| [`login`](#login) | Sign in to an account again |
| [`logout`](#logout) | Delete an account's saved token |
| [`remove`](#remove) | Remove an account from the space |

`status`, `add`, `mode`, `login`, `logout`, and `remove` act on the active space, or on the one named with the global `--space/-w` (`iobox -w work space status`).

`REF` arguments identify an account by its number, id, slot name (slug), or email address, as shown by `status`. If the same email address is in the space more than once (e.g. as `google` and `o365`), give the number.

---

## create

Create `~/.iobox/workspaces/NAME.toml`. If no space is active yet, the new one becomes active. Fails if the name already exists. Names may contain letters, digits, `_` and `-`.

```
iobox space create NAME
```

```bash
iobox space create personal
iobox space create work
```

---

## list

List all spaces and mark the active one.

```
iobox space list
```

```
  personal (active)
  work
```

---

## use

Switch the active space.

```
iobox space use NAME
```

```bash
iobox space use work
```

---

## status

Show the space's accounts: number, service and account, slot name (slug), scopes, mode, and whether a saved token exists. It never contacts Google or Microsoft.

```
iobox space status
```

```
Space: personal (active)

#  Account                  Slot          Scopes                Mode       Status
-  -----------------------  ------------  --------------------  ---------  -------------
1  google:you@gmail.com     you-gmail     email,calendar,drive  readonly   signed in
2  o365:corp@company.com    corp-company  email,calendar        standard   not signed in

Sign in with `iobox space login N`.
```

The `Slot` column is the email slot name; the account's calendar slot adds `-cal` (`you-gmail-cal`) and its drive slot `-drive` (`you-gmail-drive`). Use these with `--provider`.

If a Google account is configured and no OAuth client file exists, `status` says where it looked (`~/.iobox/credentials.json`, or `IOBOX_GOOGLE_CLIENT_SECRETS`).

---

## add

Add an account to the space and sign in to it in your browser immediately.

```
iobox space add SERVICE ACCOUNT [OPTIONS]
```

| Argument / Option | Type | Default | Description |
|---|---|---|---|
| `SERVICE` | TEXT | *(required)* | `google` or `o365` |
| `ACCOUNT` | TEXT | *(required)* | Account email address |
| `--email` | FLAG | | Enable email (Gmail / Outlook) |
| `--calendar` | FLAG | | Enable calendar (Google Calendar / Outlook Calendar) |
| `--drive` | FLAG | | Enable files: Google Drive (`google`) or OneDrive (`o365`) |
| `--mode` | TEXT | `standard` | What iobox may do with this account: `readonly`, `standard`, or `dangerous` |
| `--read` | FLAG | | Shorthand for `--mode readonly` |
| `--no-browser` | FLAG | | Sign in from another machine — see [signing in over SSH](#signing-in-over-ssh) |
| `--port` | INT | | Catch the Google redirect on this fixed port (1024–65535), for an SSH tunnel |

At least one of `--email`, `--calendar`, `--drive` is required. A `readonly` account is given read-only OAuth scopes; `standard` and `dangerous` accounts get read-write scopes. `dangerous` additionally allows sending mail and deleting — see [access modes](index.md#access-modes).

After sign-in, iobox checks that the signed-in account matches `ACCOUNT` (case-insensitive); on a mismatch the token is discarded and the account is not added.

Each `SERVICE` + `ACCOUNT` pair can be added to a space only once. To sign in again use [`login`](#login); to change its mode use [`mode`](#mode); to change its services, [`remove`](#remove) it and add it again.

```bash
iobox space add google you@gmail.com --email --calendar --drive --read
iobox space add google work@company.com --email --calendar
iobox space add google you@gmail.com --email --mode dangerous     # may send mail
iobox space add o365 corp@company.com --email --calendar
```

```
Signing in... (service: google, account: you@gmail.com)
Added #1 (google/you@gmail.com) to 'personal' — signed in ✓
  slot:   you-gmail
  mode:   readonly
  scopes: email, calendar, drive
```

Google needs an OAuth client at `~/.iobox/credentials.json` (or `IOBOX_GOOGLE_CLIENT_SECRETS`); tokens are stored at `~/.iobox/tokens/ACCOUNT/token_{readonly|standard}.json`. `o365` needs `OUTLOOK_CLIENT_ID`; its token is stored at `~/.iobox/tokens/ACCOUNT/microsoft_token_{readonly|standard}.txt`. See [Connect Google](../get-started/connect-google.md) and [Connect Microsoft 365](../get-started/connect-microsoft.md).

---

## mode

Change what iobox may do with an account.

```
iobox space mode REF MODE
```

`MODE` is `readonly`, `standard`, or `dangerous`.

```bash
iobox space mode 1 dangerous
iobox space mode corp-company readonly
```

```
#1 (google/you@gmail.com): standard → dangerous
```

Moving between `readonly` and `standard`/`dangerous` changes the OAuth scopes the account needs, so iobox asks you to sign in again:

```
#1 (google/you@gmail.com): readonly → standard
This needs a new sign-in with different permissions: `iobox space login 1`
```

`standard` ↔ `dangerous` uses the same token and takes effect immediately.

---

## login

Sign in to an account again, with its existing services and mode. Use it when a token has expired or been revoked, after `logout`, after `mode` asks for it, or when a command reports that the saved sign-in lacks a permission (e.g. *"Re-consent needed for filters"*). The new sign-in asks for every permission the account's services and mode need, so nothing granted before is dropped.

```
iobox space login REF [--no-browser] [--port N]
```

`REF` is the account's number, id, slot name or email address.

```bash
iobox space login 1
iobox space login corp-company
iobox space login you@gmail.com --no-browser
```

### Signing in over SSH

`space add` and `space login` normally open a browser on the machine iobox runs on. When that machine is reached over SSH (or has no browser), use one of these instead. Each machine signs in with its own consent: never copy token files between machines.

**Paste back the redirect (`--no-browser`)** — the default inside an SSH session. iobox prints a sign-in URL; open it in a browser on any machine and sign in. Google then sends the browser to `http://localhost:8085/?…`, which fails to load: copy the full address from the address bar and paste it at the prompt. For `o365` accounts, `--no-browser` uses Microsoft's device-code flow instead (enter the printed code at microsoft.com/devicelogin).

```bash
ssh brisket
iobox space login you@gmail.com            # SSH detected: prints the URL
```

**Forward the redirect (`--port N`, Google accounts)** — iobox listens on a fixed port (1024–65535) and prints the tunnel to open from the machine with the browser:

```bash
iobox space login you@gmail.com --port 8765
# Waiting for the sign-in redirect on localhost:8765.
# From the machine with the browser, forward the port first:
#
#     ssh -N -L 8765:localhost:8765 brisket
```

Run the `ssh -L` line on your laptop (Tailscale hostnames work too), then open the printed URL there. Add `--no-browser` as well to stop iobox trying to open a browser on the remote machine.

---

## logout

Delete the account's saved token. The account stays in the space, and the token is not revoked with the provider. Run `iobox space login REF` to sign in again.

```
iobox space logout REF
```

```bash
iobox space logout 2
```

---

## remove

Remove an account from the space. Its token file stays on disk until you run `logout` (run that first if you want it gone).

```
iobox space remove REF [OPTIONS]
```

| Option | Short | Description |
|---|---|---|
| `--yes` | `-y` | Skip the confirmation prompt |

```bash
iobox space remove corp-company --yes
```
