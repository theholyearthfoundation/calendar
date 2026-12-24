<div align="center">

# The Holy Earth Foundation Calendar

*The Holy Earth Foundation's own calendar: one file per event, feeds for every other site, and nothing fetched from elsewhere.*

![Calendar](https://img.shields.io/badge/Calendar-theholyearthfoundation-64748b?style=flat-square)
![Built with](https://img.shields.io/badge/Built_with-Python_standard_library-64748b?style=flat-square)

**You are here:** The Holy Earth Foundation › `calendar` · public · live at <https://theholyearthfoundation.github.io/calendar/>

</div>

## TL;DR

1. **One file per event** in `events/<year>/`, its time, place and words in the front matter ([`SCHEMA.md`](SCHEMA.md)).
2. **`python3 -I tools/calgen.py check`** builds the site into `dist/` and checks it: a bad file stops the build with
   its name and the reason. On GitHub, `.github/workflows/publish.yml` does the same and publishes to Pages.
3. **Visitors** see what's on in their own time zone, in a list or a month, filter by tag, add one event or
   subscribe to all of them (`calendar.ics`).
4. **Other sites** read `feeds/events.json` and `feeds/rss.xml` ([`FEEDS.md`](FEEDS.md), [`DOWNSTREAM.md`](DOWNSTREAM.md)).
5. **Where it follows a public calendar**, `python3 -I scripts/sync.py` reads it again and shows the changes as a
   diff of event files; `--write` applies them. It never runs by itself.

## Add or change an event

Copy an event file, give it a new `uid` and a new name (`events/2027/2027-01-14-words.md`), change what changed,
then run `python3 -I tools/calgen.py check`. When the time or place of an event changes, raise its `sequence` by one,
so calendar apps that already hold it update it. An event that ends for good moves to `events/retired/` with `git mv`.

## What this calendar never holds

A meeting link, a passcode, a phone number, an email address, a private home's address. The build refuses them.
One exception, since December 24, 2026: the own link of a meeting open to the public, as its community publishes it on
a public page, with that page and the day it was read ([`SCHEMA.md`](SCHEMA.md#the-one-exception-a-public-meetings-own-link)).
No event here carries one.
Each event links to its community's own page for how to join.

## Suggest a change

Open an issue or a pull request in this repository.
