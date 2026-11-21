# search

Search email, calendar events, and files across every account in the workspace with one query.

**Access mode:** `readonly` and above.

## Syntax

```
iobox search QUERY [OPTIONS]
```

| Option | Short | Type | Default | Description |
|---|---|---|---|---|
| `QUERY` | | TEXT | *(required)* | Search text |
| `--types` | `-t` | TEXT | `email,event,file` | Comma-separated subset of `email`, `event`, `file` |
| `--max` | `-n` | INT | `10` | Maximum results **per type** |

`search` always fans out across every slot; there is no `--provider`. For one account or type-specific options (date windows, spam/trash, …) use [`email search`](email.md#search), [`events list`](events.md#list), or [`files list`](files.md#list).

## What gets searched

- **Email:** every email account, using the query as provider search text (Gmail syntax works on Gmail accounts). No date window is applied.
- **Events:** every calendar, from 90 days ago onward, matching the query text.
- **Files:** every drive, matching the query text.

Results are merged and sorted newest first — by start time for events, modified time for files, and date for emails. If an account fails, the others still return and the failure is printed as a warning.

## Examples

```bash
iobox search "Henderson"
iobox search "invoice" --types email,file -n 20
iobox -w work search "offsite"
```

```
Type   Date              Title                                              Account
-----------------------------------------------------------------------------------------------
event  2026-11-12 10:00  Henderson kickoff                                  work-gmail-cal
       id: 5k2v9m1q8r7t6s5p4o3n2m1l0k
email  2026-11-03 09:12  Re: Henderson contract                             work-gmail
       id: 18e4a2b3c1d5f6a7
file   2026-10-28 16:40  Henderson proposal v3                              work-gmail-drive
       id: 1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgVE2upms
```

Pass an id and its account to the matching command — `iobox email get ID --provider work-gmail`, `iobox events get ID --provider work-gmail-cal`, `iobox files get ID --provider work-gmail-drive`.
