# An event file

One event, one file: `events/<year>/<first day>-<words>.md`. The front matter (between the two `---` lines) is a
small, strict subset of YAML: one `name: value` per line, lists as `[a, b]` or as `- item` lines, text in quotes
when it holds a colon or a `#`. The Markdown below the front matter is the event's longer text.

`python3 -I tools/calgen.py check` reads every file. **A file that breaks a rule stops the build**, with its name and
the reason, for example:

```
The calendar was not built. Fix these event files:
  events/2027/2027-01-14-monthly-teaching.md: end must be after start
  events/2026/2026-12-20-sunday-gathering.md: more_url carries a join link (zoo…): this calendar never publishes one.
```

## The fields

| Field | Needed | What it is |
| --- | --- | --- |
| `uid` | yes | Stable id, never reused, never changed: 3 to 91 lowercase letters, digits and hyphens. Calendar apps know the event by it. |
| `title` | yes | The event's name, as its community writes it. |
| `start` | yes | Local start in `timezone`: `2026-12-20T10:30`. A date alone (`2026-12-20`) makes an all-day event. |
| `end` | yes | Local end, after `start`. For an all-day event, the last day (inclusive): a Friday-to-Sunday weekend ends on the Sunday. |
| `timezone` | no | An IANA zone (`America/New_York`). Default: the calendar's own (`calendar.toml`). A local time that does not exist (the hour skipped when clocks go forward) is refused. |
| `where` | yes | `online`, or the place as its community publishes it: a city and state, or a public venue. **Never a private home's address.** |
| `repeat` | no | An RFC 5545 rule: `FREQ=WEEKLY;BYDAY=WE`, `FREQ=MONTHLY;BYDAY=1FR`, `FREQ=MONTHLY;BYDAY=-1SU`, `FREQ=WEEKLY;INTERVAL=2;BYDAY=WE`, `FREQ=DAILY`, with `UNTIL=20271231` or `COUNT=6`. Supported: FREQ, INTERVAL, COUNT, UNTIL, BYDAY (numbered only with MONTHLY), BYMONTHDAY, BYMONTH, WKST. Anything else is refused by name. |
| `except` | no | Occurrences that do not happen, as their local starts: `[2026-12-30T19:00]`. Only with `repeat`. |
| `summary` | yes | One or two plain sentences. |
| `flyer` | no | An image in `assets/` (`.jpg`, `.png`, `.webp`, `.gif`, `.svg`, `.avif`). |
| `flyer_alt` | with a flyer | What the flyer shows, for a screen reader. |
| `ticketing_url` | no | Where to register or give: a Zeffy campaign, for example. It reaches the page, the `.ics` description, `events.json`, `rss.xml` and the webhook. |
| `more_url` | no | The community's own page for the event, or how to join it. |
| `tags` | no | Short lowercase words to filter by: `[online, ceremony]`. |
| `status` | no | `confirmed` (default), `tentative` or `cancelled`. A cancelled event stays listed, marked, so a calendar app that holds it learns it is off. |
| `source` | yes | The public page this event was read from, or, for a calendar its keeper shares only by link, its name in words ("O-R-G's own published calendar"): never that calendar's address. |
| `source_read` | yes | The day it was read: `2026-12-17`. |
| `source_note` | no | Which calendar or section of that page. |
| `updated` | no | The day this file last changed in substance (default: `source_read`). It becomes the event's `DTSTAMP`. |
| `sequence` | no | Raise it by one when the time or place changes, so calendar apps that hold the event update it. |
| `sync`, `sync_key` | no | Written by `scripts/sync.py`: which source keeps the file, and a hash of the source's own id (never the id itself). |
| `keep` | no | Fields the sync leaves as they are in this file: `[summary, body]` keeps a hand-written summary and text. |
| `example` | no | `true` for the template's own example events; the page then says the events are examples. |

## What no file may carry

The build refuses, anywhere in an event (title, place, summary, links, text):

- **a join link** (Zoom, Google Meet, Teams, Telegram, Signal and WhatsApp invitations),
- **join details**: a passcode, a password, a meeting id,
- **an email address**,
- **a phone number** (seven or more digits in a run).

A calendar adds its own patterns in `calendar.toml` under `[privacy] forbid`. The same check runs again over every
built file. Each event links to its community's own page for how to join.

## The file's name and place

`events/2026/2026-12-20-sunday-gathering.md`: the folder is the year of the first day, the name starts with the
first day. A repeating event keeps the day it started. An event that ends for good moves to `events/retired/` with
`git mv`; the build skips `events/retired/` and `events/drafts/`.
