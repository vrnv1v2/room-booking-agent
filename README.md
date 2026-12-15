# Robin room-booking agent (MIT Sloan)

Books your preferred Sloan study or interview rooms every night, in back-to-back 2-hour slots,
unless you tell it not to. Ships in **dry-run mode** (no Save click) until you switch that off.

## How it works

Sloan's Robin opens a ready-made booking form from an address like
`.../officeV2?...&event=new&space_id=112837&started_at=...&ended_at=...`.
So the agent never clicks the map, calendar or time pickers. For each slot it:

1. Opens that address for your first-choice room (Boston time converted to UTC).
2. Types the title (`Study`) and clicks **Save**.
3. Reads Robin's own reply to the save. Success: done. Conflict: tries the next room.
4. Records the booking in `bookings.yaml`, so a rerun never double-books.

Each room's `space_id` is found once by `discover_spaces.py`, which reads the room list Robin's
page already loads to draw the map.

## Setup

```bash
pip install -r requirements.txt
python login.py                   # sign in with Touchstone + Duo, then press Enter
python discover_spaces.py         # finds the IDs of your rooms -> spaces.yaml
python book_room.py --watch       # dry run in a visible browser
python check_setup.py
```
`discover_spaces.py` lists any room it couldn't find. Add that room's floor to `floors` in
`config.yaml` (the `locations=` and `levels=` numbers in Robin's address bar), or run
`python discover_spaces.py --click` and click the missing rooms on the map.

A dry run proves the form opens for each room, but not that the room is free: only a real
Save can tell. Set `dry_run: false`, run `python book_room.py` once, and check Robin.

## Run it every night

**Windows:**
```
schtasks /create /tn "Robin agent" /sc daily /st 23:30 /tr "C:\path\to\python.exe C:\path\to\robin-agent\book_room.py"
```
**macOS/Linux** (`crontab -e`): `30 23 * * * cd /path/to/robin-agent && python3 book_room.py >> run.log 2>&1`

The laptop must be awake then. `days_ahead: 1` books tomorrow.

## Exceptions, in plain English

```bash
python override.py "don't book wednesday"
python override.py "thursday 3pm to 5pm"
python override.py "friday E52-090K"
python override.py list
python override.py undo wednesday
```
It replies with the exact date it understood. A bare weekday means the next one, never today.

## Settings (`config.yaml`)

| Key | Meaning |
|---|---|
| `rooms` | Preference order. Only the code at the start (`E52-090L`) must match Robin |
| `start`, `end`, `slot_hours` | Your window, split into back-to-back slots |
| `days_ahead`, `weekdays` | Which day each run books |
| `floors` | Where `discover_spaces.py` looks for your rooms |
| `title` | Event title Robin requires |
| `browser` | `msedge` (your installed Edge) or `chromium` |
| `dry_run` | `true` = never clicks Save |
| `ntfy_topic` | Optional phone notifications via the free ntfy app |

## Security: how your MIT login is handled

- **Your password never touches this code.** `login.py` opens a normal browser on MIT's
  Touchstone page; you type your password and approve Duo yourself.
- **What's stored is session cookies,** in `robin-profile/`. Treat that folder like a password:
  it's owner-only (`chmod 700`), in `.gitignore`, and should never go into Dropbox, OneDrive or
  a shared drive. Delete it to revoke the session. Keep full-disk encryption on.
- **Where it connects:** only Sloan's Robin (and Touchstone, when Robin sends you there),
  plus `ntfy.sh` if you set a topic. `check_setup.py` lists every URL in the code.
- **Rules still apply:** check Sloan's booking limits and Robin's terms. Book only what you'll
  use, check in, and cancel what you won't need.

## Files

| File | Purpose |
|---|---|
| `config.yaml` | Your settings |
| `login.py` | Manual sign-in, saves the session |
| `discover_spaces.py` | Finds room IDs -> `spaces.yaml` |
| `book_room.py` | The nightly agent |
| `robin_steps.py` | Builds Robin's booking address, fills Title, clicks Save, checks the reply |
| `override.py` | Plain-English exceptions -> `overrides.yaml` |
| `notify.py` | Print or push the result |
| `check_setup.py` | Safety and config checks |
| `bookings.yaml` | What the agent booked (created automatically) |

## Troubleshooting

- **"Session expired":** run `python login.py`.
- **Every slot says "no room free" but rooms look open:** Robin's Title field or Save button may
  have been renamed. Run `book_room.py --watch` and look at `screenshots/`.
- **You booked or cancelled a slot by hand:** edit `bookings.yaml` so the agent knows.
