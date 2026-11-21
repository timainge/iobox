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

`REF` arguments identify an account by its number, id, or slug, as shown by `status`.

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
| `--drive` | FLAG | | Enable Google Drive. Rejected for `o365` |
| `--mode` | TEXT | `standard` | What iobox may do with this account: `readonly`, `standard`, or `dangerous` |
| `--read` | FLAG | | Shorthand for `--mode readonly` |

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
Opening browser to sign in... (service: google, account: you@gmail.com)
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

Sign in to an account again, with its existing services and mode. Use it when a token has expired or been revoked, after `logout`, or after `mode` asks for it.

```
iobox space login REF
```

```bash
iobox space login 1
iobox space login corp-company
```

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
