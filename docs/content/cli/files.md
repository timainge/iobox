# files

Cloud files across the drive accounts in a workspace.

Each account added with `--drive` contributes a file slot named `<slug>-drive` (`you@gmail.com` → `you-gmail-drive`). `iobox space add` only accepts `--drive` for Google, so drive slots are Google Drive in practice; a OneDrive slot exists only if `drive` is added to an `o365` entry in the space's TOML by hand.

## Subcommands

| Command | Mode | Description |
|---|---|---|
| [`list`](#list) | `readonly` | Search files across every drive |
| [`get`](#get) | `readonly` | Print file metadata as Markdown |
| [`save`](#save) | `readonly` | Save file metadata to a Markdown file |
| [`upload`](#upload) | `standard` | Upload a local file |
| [`mkdir`](#mkdir) | `standard` | Create a folder |
| [`delete`](#delete) | `dangerous` | Trash or delete a file |

The mode is the lowest one that allows the command, for both the global `--mode` and the account's own mode — see [access modes](index.md#access-modes).

`list` queries every drive unless `--provider` is given. The other subcommands act on one drive: the only one, or the one named with `--provider` when there are several. `list` prints each file's slot and id, ready to pass back.

---

## list

Search for files. The query is required, to avoid listing everything.

```
iobox files list QUERY [OPTIONS]
```

| Option | Short | Type | Default | Description |
|---|---|---|---|---|
| `QUERY` | | TEXT | *(required)* | Search text |
| `--max` | `-n` | INT | `20` | Maximum results |
| `--provider` | | TEXT | all | Only this file slot (e.g. `you-gmail-drive`) |

An unknown `--provider` is an error that lists the available file slots.

```bash
iobox files list "Q4 report"
iobox files list "budget" --provider you-gmail-drive -n 50
```

```
Name                                     Modified          Type                           Account
----------------------------------------------------------------------------------------------------
Q4 Report                                2026-01-10 16:20  application/vnd.google-apps.do you-gmail-drive
    id: 1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgVE2upms
```

---

## get

Print file metadata as Markdown.

```
iobox files get FILE_ID [--provider SLOT]
```

```bash
iobox files get 1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgVE2upms
```

---

## save

Save file **metadata** (not the file's content) as a Markdown file named `{slugified-name}_{short-id}.md`. The id suffix (the file id if short, otherwise a 10-character hash of it) keeps files with the same name apart; saving the same file again overwrites its own Markdown file. A file whose name has no usable characters is saved as `file_{short-id}.md`.

```
iobox files save FILE_ID [-o DIR] [--provider SLOT]
```

| Option | Short | Default | Description |
|---|---|---|---|
| `--output` | `-o` | `.` | Output directory (created if missing) |
| `--provider` | | | File slot |

```bash
iobox files save 1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgVE2upms -o ./files
```

To get a file's text or bytes, use the MCP tools `get_file_content` / `download_file` or the [SDK](../sdk/providers.md#fileprovider). See [Output format](../reference/output-format.md#file).

---

## upload

Upload a local file.

```
iobox files upload LOCAL_PATH [OPTIONS]
```

| Option | Default | Description |
|---|---|---|
| `--parent-id` | root | Parent folder ID |
| `--name` | the file's name | Name in the drive |
| `--provider` | | File slot to upload to |

```bash
iobox files upload ./report.pdf
iobox files upload ./report.pdf --parent-id FOLDER_ID --name "Q1 Report.pdf"
```

---

## mkdir

Create a folder.

```
iobox files mkdir NAME [--parent-id ID] [--provider SLOT]
```

```bash
iobox files mkdir "2026 Reports"
iobox files mkdir "Q1" --parent-id PARENT_FOLDER_ID
```

---

## delete

Move a file to the trash, or delete it permanently with `--permanent`. Asks for confirmation unless `--yes` is given. Needs `dangerous`.

```
iobox files delete FILE_ID [OPTIONS]
```

| Option | Short | Description |
|---|---|---|
| `--permanent` | | Delete permanently (skip the trash) |
| `--yes` | `-y` | Skip the confirmation prompt |
| `--provider` | | File slot |

```bash
iobox --mode dangerous files delete FILE_ID --yes
iobox --mode dangerous files delete FILE_ID --permanent --yes
```

!!! warning
    On OneDrive, deletion without `--permanent` goes to the recycle bin; `--permanent` (OneDrive for Business / SharePoint only) deletes immediately.
