# The feeds (version 1.0)

Every build writes, at the calendar's address (`https://<org>.github.io/calendar/`):

| File | For | What it is |
| --- | --- | --- |
| `calendar.ics` | people | The whole calendar, RFC 5545. Subscribe to it in Apple Calendar, Google Calendar or Outlook. |
| `ics/<uid>.ics` | people | One event ("Add to my calendar"). |
| `feeds/events.json` | sites and bots | Every event, documented below. |
| `feeds/rss.xml` | sites and bots | RSS 2.0: one item per event, in the order of their next date. |
| `e/<uid>/` | people | One page per event, the address every feed links to. |

Nothing at these addresses changes shape without a new `version`. A new field may be added within 1.x; a field is
never renamed or removed within 1.x.

## calendar.ics

- `VERSION:2.0`, `METHOD:PUBLISH`, `X-WR-CALNAME`, `X-WR-TIMEZONE`, `REFRESH-INTERVAL` and `X-PUBLISHED-TTL` of six
  hours (a hint; Google decides its own pace, usually several hours).
- One `VTIMEZONE` for every zone an event uses, from the system's zone database, as a yearly rule.
- Each `VEVENT`: `UID` (`<uid>.<org>.github.io`, stable), `DTSTAMP` and `LAST-MODIFIED` (the file's `updated` or
  `source_read`), `DTSTART`/`DTEND` with `TZID` (or `VALUE=DATE`), `RRULE` (`UNTIL` in UTC) and `EXDATE`, `SUMMARY`,
  `DESCRIPTION` (the summary, the text, the registration and "more" links, and the event's page), `LOCATION`, `URL`,
  `CATEGORIES` (the tags), `STATUS`, `SEQUENCE`. A public meeting with a `join_url` ([`SCHEMA.md`](SCHEMA.md)) has that
  link as its `URL` and as `CONFERENCE` (RFC 7986), and in its description with the page that publishes it.
- Lines end CRLF and are folded at 75 octets, never inside a character; text is escaped. `check` reads every file back
  and refuses one that breaks these rules, then compares it event by event with `events.json`.

## feeds/events.json

```json
{
  "version": "1.0",
  "generated": "2026-12-17T12:00:00Z",
  "generator": "calendar-template calgen 1.0",
  "calendar": { "name", "home", "url", "timezone", "ics", "rss", "json", "description" },
  "events": [
    {
      "uid": "entheo-sunday-gathering-62881b",
      "title": "Sunday Gathering",
      "summary": "Share insights and explore the Mystery together",
      "body_markdown": "…", "body_html": "<p>…</p>",
      "start": "2026-12-20T10:30:00", "end": "2026-12-20T12:00:00",
      "all_day": false,
      "timezone": "America/New_York",
      "repeat": null,            "except": [],
      "where": "online",         "online": true,
      "tags": ["assembly", "online"],
      "status": "confirmed",
      "url": "https://<org>.github.io/calendar/e/<uid>/",
      "ics": "https://<org>.github.io/calendar/ics/<uid>.ics",
      "flyer": null,             "flyer_alt": null,
      "ticketing_url": "https://www.zeffy.com/…",
      "more_url": "https://…",
      "join_url": null,          "join_source": null,   "join_read": null,
      "source": "https://…",     "source_read": "2026-12-17",
      "updated": "2026-12-17",   "sequence": 0,
      "next": [ { "start": "2026-12-20T15:30:00Z", "end": "2026-12-20T17:00:00Z" } ]
    }
  ]
}
```

- `start`, `end` and `except` are local times in `timezone`; `next` holds the next six occurrences in UTC, from the
  day of the build. Events are ordered by their next occurrence; an event with none left is last.
- `repeat` is the RFC 5545 rule as `calendar.ics` carries it, or `null`.
- `flyer` is an absolute address on this site, or `null`.
- `join_url` is a public meeting's own join link, or `null` (added on December 24, 2026). It comes with `join_source`,
  the community's public page that publishes it, and `join_read`, the day it was read there. Show the three together.
- `source` is the public page an event was read from, or, for a calendar shared only by link, its name in words.

## The webhook's payload

When a push to `main` changes the set of events (one added, removed, or changed in anything a reader sees), and the
repository has the secret `CALENDAR_WEBHOOK_URL`, `publish.yml` POSTs this once, after the site is live:

```json
{
  "type": "calendar.events.changed",
  "version": "1.0",
  "calendar": { "name", "home", "url", "ics", "json", "rss" },
  "added":   [ { "uid", "title", "summary", "url", "ics", "flyer", "ticketing_url", "more_url", "tags", "next", "timezone" } ],
  "changed": [ { …the same… } ],
  "removed": [ "uid", … ],
  "generated": "2026-12-17T12:00:00Z"
}
```

`Content-Type: application/json`. No secret is sent in the body. `python3 -I tools/calgen.py payload OLD NEW` prints
it from two copies of `events.json` (and exits 3 when nothing changed).
