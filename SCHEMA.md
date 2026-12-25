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
| `join_url` | no | A public meeting's own join link, exactly as its community publishes it. Only with the three fields below, and only by the rule under [The one exception](#the-one-exception-a-public-meetings-own-link). |
| `join_source` | with a `join_url` | The community's own public page that publishes that exact link. |
| `join_read` | with a `join_url` | The day the link was read on that page: `2026-12-24`. |
| `open_to_public` | with a `join_url` | `true`: no membership, sign-up or payment stands before the meeting. |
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

The build refuses, anywhere in an event (title, place, summary, links, text, comments), with
[one exception](#the-one-exception-a-public-meetings-own-link):

- **a join link** (Zoom, Google Meet, Teams, Telegram, Signal and WhatsApp invitations),
- **join details**: a passcode, a password, a meeting id,
- **an email address**,
- **a phone number** (seven or more digits in a run).

A calendar adds its own patterns in `calendar.toml` under `[privacy] forbid`. The same check runs again over every
built file. Each event links to its community's own page for how to join.

## The one exception: a public meeting's own link

*Changed on December 24, 2026, on Christopher's word: "we can make these exceptions to what is in most cases a public
meeting setting". Until that day no calendar carried any join link.*

**Allowed:** the join link of a meeting that is open to the public, in the field `join_url` and nowhere else, when the
same event also carries all three of these:

- `join_source`: the address of the community's own **public** page that publishes that exact link,
- `join_read`: the day it was read there,
- `open_to_public: true`: no membership, sign-up or payment stands before the meeting.

The link is a meeting's room at Zoom or Google Meet, copied whole. A passcode that is part of the link the community
publishes travels inside the link and nowhere else. The page and the `.ics` show the link with its source beside it.

**Still refused:**

- a `join_url` with any of the three missing, or in a calendar whose `calendar.toml` does not say `join_links = true`
  under `[privacy]`,
- a join link, a passcode, a meeting id, an email address or a phone number in any other field, in the text or in a
  comment,
- a group chat's invitation, a registration page or a link made for one person,
- a link known only from a private message, an email, a members' space, or a page that asks for a sign-up first.

**Never:** Entheo Community's events, which are behind a donation, on any calendar that lists them; and any
members-only, private or closed event. An event with a `ticketing_url` (register or give) carries no join link either.
When the community takes the link off its page, the four fields come out of the event. An event whose own title,
summary or text calls it a closed, private or members-only meeting is refused a link too.

## Closed and private events

A closed meeting that its community publishes itself may be listed here as the community writes it, with no way in.
Anything more, and any event the community does not publish, stays out of this repository. A home that needs to keep such
events has a private lane: [`PRIVATE-LANE.md`](PRIVATE-LANE.md). The build refuses a private lane's file here, in a draft
or a retired event too.

## The file's name and place

`events/2026/2026-12-20-sunday-gathering.md`: the folder is the year of the first day, the name starts with the
first day. A repeating event keeps the day it started. An event that ends for good moves to `events/retired/` with
`git mv`; the build skips `events/retired/` and `events/drafts/`.
