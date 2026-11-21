# events

Calendar events across the calendar accounts in a workspace (Google Calendar and Outlook Calendar).

Each account added with `--calendar` contributes a calendar slot named `<slug>-cal` (`you@gmail.com` → `you-gmail-cal`). Run `iobox space status` to see the slugs.

## Subcommands

| Command | Mode | Description |
|---|---|---|
| [`list`](#list) | `readonly` | List events across every calendar |
| [`get`](#get) | `readonly` | Print one event as Markdown |
| [`save`](#save) | `readonly` | Save one event to a Markdown file |
| [`create`](#create) | `standard` | Create an event |
| [`rsvp`](#rsvp) | `standard` | Respond to an invitation |
| [`delete`](#delete) | `dangerous` | Delete an event |

The mode is the lowest one that allows the command, for both the global `--mode` and the account's own mode — see [access modes](index.md#access-modes).

`list` queries every calendar unless `--provider` is given. The other subcommands act on one calendar: the only one, or the one named with `--provider` when there are several. `list` prints each event's slot and id, ready to pass back.

---

## list

```
iobox events list [OPTIONS]
```

| Option | Short | Type | Default | Description |
|---|---|---|---|---|
| `--query` | `-q` | TEXT | | Only events matching this text |
| `--days` | `-d` | INT | `30` | Days back to start from |
| `--after` | | DATE | | Start date; overrides `--days` |
| `--before` | | DATE | | End date, inclusive; no upper bound if omitted |
| `--max` | `-n` | INT | `25` | Maximum results |
| `--provider` | | TEXT | all | Only this calendar slot (e.g. `you-gmail-cal`) |

With no options, `list` shows events from 30 days ago onward. An unknown `--provider` is an error that lists the available calendar slots.

```bash
iobox events list
iobox events list --after 2026-01-01 --before 2026-03-31
iobox events list -q "standup" --provider you-gmail-cal
```

```
Title                                    Start             End               Account
--------------------------------------------------------------------------------------------
Quarterly planning                       2026-01-12 10:00  2026-01-12 11:00  you-gmail-cal
    id: 5k2v9m1q8r7t6s5p4o3n2m1l0k
Dentist                                  2026-01-20 15:30  2026-01-20 16:00  corp-company-cal
    id: AAMkAGI2T...
```

---

## get

Print a calendar event as Markdown.

```
iobox events get EVENT_ID [--provider SLOT]
```

```bash
iobox events get abc123xyz --provider you-gmail-cal
```

---

## save

Save a calendar event as a Markdown file named `{slugified-title}_{short-id}.md`. The id suffix (the event id if short, otherwise a 10-character hash of it) keeps events with the same title apart; saving the same event again overwrites its own file. An event with no title is saved as `event_{short-id}.md`.

```
iobox events save EVENT_ID [-o DIR] [--provider SLOT]
```

| Option | Short | Default | Description |
|---|---|---|---|
| `--output` | `-o` | `.` | Output directory (created if missing) |
| `--provider` | | | Calendar slot |

```bash
iobox events save abc123xyz -o ./events
```

See [Output format](../reference/output-format.md#event).

---

## create

Create a calendar event.

```
iobox events create --title TITLE --start DATETIME --end DATETIME [OPTIONS]
```

| Option | Short | Type | Default | Description |
|---|---|---|---|---|
| `--title` | `-t` | TEXT | *(required)* | Event title |
| `--start` | | TEXT | *(required)* | Start, ISO 8601 (e.g. `2026-04-01T09:00:00+10:00`), or `YYYY-MM-DD` with `--all-day` |
| `--end` | | TEXT | *(required)* | End, same format |
| `--attendee` | `-a` | TEXT | | Attendee email (repeatable) |
| `--description` | | TEXT | | Description |
| `--location` | `-l` | TEXT | | Location |
| `--all-day` | | FLAG | | All-day event |
| `--provider` | | TEXT | | Calendar slot to create it in |

A datetime without a UTC offset is taken as local time (your machine's timezone for Google Calendar, the mailbox timezone for Outlook). Include an offset to be explicit.

```bash
iobox events create \
  --title "Team Standup" \
  --start "2026-04-01T09:00:00+10:00" \
  --end "2026-04-01T09:30:00+10:00" \
  -a alice@example.com -a bob@example.com
```

```
Created event 'Team Standup' on you-gmail-cal (id: abc123xyz)
```

---

## rsvp

Respond to an invitation.

```
iobox events rsvp EVENT_ID --response RESPONSE [--provider SLOT]
```

`--response` / `-r` is `accepted`, `declined`, or `tentative` (exact values).

```bash
iobox events rsvp abc123xyz -r accepted
iobox events rsvp abc123xyz -r declined --provider corp-company-cal
```

---

## delete

Delete a calendar event. Asks for confirmation unless `--yes` is given. Needs `dangerous`.

```
iobox events delete EVENT_ID [--yes] [--provider SLOT]
```

```bash
iobox --mode dangerous events delete abc123xyz --yes
```
