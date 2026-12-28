#!/usr/bin/env python3
"""calgen: a calendar a home hosts itself, built from one Markdown file per event.

Standard library only (Python 3.11 or newer). Run it with -I:

  python3 -I tools/calgen.py build  [--out dist] [--today YYYY-MM-DD]
      Validate every event file, then write the site into dist/: index.html, one page and one .ics per event,
      calendar.ics, feeds/events.json, feeds/rss.xml and .nojekyll.
  python3 -I tools/calgen.py check  [--out dist] [--today YYYY-MM-DD]
      Build, then read every .ics back with this file's own reader, check it against RFC 5545's rules that
      matter for Apple Calendar and Google Calendar, and compare it event by event with feeds/events.json.
  python3 -I tools/calgen.py expand <uid> [--weeks 4] [--today YYYY-MM-DD]
      Print one event's next occurrences, in its own zone and in UTC.
  python3 -I tools/calgen.py payload OLD.json NEW.json
      Print the webhook's payload when the set of events changed; exit 3 when nothing changed.
  python3 -I tools/calgen.py guard --public PATH [--root .]
      Run in a private lane (PRIVATE-LANE.md): fail when anything private to it is found in the public calendar at
      PATH, in its files or in its history.

In a private lane (calendar.toml, [privacy] lane = "private") build and check write no page and no public feed: only
the .ics files and a plain list, into for-members/.

A bad event file stops the build with its name and the reason. The schema is SCHEMA.md; the feed is FEEDS.md.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import tomllib
import urllib.parse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

HERE = os.path.dirname(os.path.abspath(__file__))
FEED_VERSION = "1.0"
GENERATOR = "calendar-template calgen 1.0"
UTC = dt.timezone.utc


class EventError(Exception):
    """A problem with one event file. str() is "<file>: <reason>"."""

    def __init__(self, where: str, why: str):
        super().__init__(f"{where}: {why}")
        self.where, self.why = where, why


# ─────────────────────────────────────────────────────────────────────────────────────────────── the schema ──

# name: (kind, required, what it is). Kinds: str, text, when, whens, rrule, url, path, tags, list, int, bool, date.
SCHEMA: dict[str, tuple[str, bool, str]] = {
    "uid": ("uid", True, "stable id, never reused: lowercase letters, digits and hyphens"),
    "title": ("str", True, "the event's name, as its community writes it"),
    "start": ("when", True, "local start in `timezone`: 2026-12-20T10:30, or a date for an all-day event"),
    "end": ("when", True, "local end; for an all-day event, the last day (inclusive)"),
    "timezone": ("tz", False, "IANA zone, such as America/New_York (default: the calendar's own)"),
    "where": ("str", True, "\"online\", or the place as its community publishes it"),
    "repeat": ("rrule", False, "an RFC 5545 rule for a repeating event, such as FREQ=WEEKLY;BYDAY=WE"),
    "except": ("whens", False, "occurrences that do not happen, as local starts"),
    "summary": ("str", True, "one or two plain sentences"),
    "flyer": ("path", False, "an image in assets/"),
    "flyer_alt": ("str", False, "what the flyer shows, for a screen reader (needed with a flyer)"),
    "ticketing_url": ("url", False, "where to register or give (a Zeffy campaign, for example)"),
    "more_url": ("url", False, "the community's own page for this event, or how to join it"),
    "join_url": ("join", False, "a public meeting's own join link, exactly as its community publishes it on a public page"),
    "join_source": ("url", False, "the community's own public page that publishes that exact link (needed with join_url)"),
    "join_read": ("date", False, "the day the link was read on that page (needed with join_url)"),
    "open_to_public": ("bool", False, "true: no membership, sign-up or payment stands before the meeting (needed with join_url)"),
    "tags": ("tags", False, "short lowercase words to filter by"),
    "status": ("status", False, "confirmed (default), tentative or cancelled"),
    "source": ("source", True, "the public page this event was read from, or, for a calendar shared only by link, its name in words"),
    "source_read": ("date", True, "the day it was read"),
    "source_note": ("str", False, "which calendar or section of that page"),
    "updated": ("date", False, "the day this file last changed in substance (default: source_read)"),
    "sequence": ("int", False, "raise it by one when the time or place changes (default 0)"),
    "sync": ("str", False, "the name of the sync source that keeps this file"),
    "sync_key": ("str", False, "the sync's own key for the source event (a hash, never the source's id)"),
    "keep": ("list", False, "fields the sync leaves as they are here"),
    "example": ("bool", False, "true for the template's example events"),
}
# The private lane's own words (PRIVATE-LANE.md). A public calendar refuses every one of them.
PRIVATE_SCHEMA: dict[str, tuple[str, bool, str]] = {
    "visibility": ("lane", True, "private: this file never goes into a public repository"),
    "who": ("str", True, "who the event is for, in the community's own words"),
    "public_uid": ("uid", False, "the uid of the same event on the home's public calendar, where the community publishes it"),
    "member_join_url": ("join", False, "the way in for the event's own people, given by the community for this purpose"),
    "member_join_given_by": ("str", False, "who gave it for this purpose, by role and never by name (needed with member_join_url)"),
    "member_join_given_on": ("date", False, "the day it was given (needed with member_join_url)"),
}
PRIVATE_UID = "private-"
# What marks a file as private wherever it is copied: its own words at the start of a line, or its uid.
PRIVATE_MARKS = re.compile(r"(?mi)^[ \t]*[\"']?(?:visibility[\"']?[ \t]*[:=][ \t]*[\"']?private\b|member_join_[a-z_]+[\"']?[ \t]*[:=]"
                           r"|lane[ \t]*=[ \t]*[\"']private)|\buid[\"']?[ \t]*[:=][ \t]*[\"']?private-")
STATUSES = ("confirmed", "tentative", "cancelled")
UID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,90}$")
TAG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")
FILE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})-[a-z0-9][a-z0-9-]*\.md$")

# What may never be in an event, a feed or a page: join details and ways to reach a person. A calendar adds its own.
DEFAULT_FORBID = [
    (r"zoom\.us|zoom\.com/j|meet\.google\.com|teams\.microsoft\.com|t\.me/|signal\.group|chat\.whatsapp", "a join link"),
    (r"(?i)pass ?code|password|meeting id|pwd=", "join details (a passcode or meeting id)"),
    (r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+", "an email address"),
    (r"(?<![\w-])\+?\(?\d{1,4}\)?(?:[\s.-]?\d){7,}(?![\w-])", "a phone number"),
]

# The one exception (Dec 24, 2026; SCHEMA.md, "The one exception"): a public meeting's own link, in
# join_url and nowhere else, with the three fields that say where it is published, when it was read, and that the
# meeting is open to the public. Only in a calendar whose calendar.toml says [privacy] join_links = true.
JOIN_FIELDS = ("join_url", "join_source", "join_read", "open_to_public")
# A meeting's room at a video service: never a group chat's invitation, a registration page or a personal link.
JOIN_ROOM = re.compile(r"^https://(?:(?:[a-z0-9-]+\.)?zoom\.us/j/\d{9,11}(?:\?pwd=[A-Za-z0-9._-]+)?"
                       r"|meet\.google\.com/[a-z]{3}-[a-z]{4}-[a-z]{3})$")
# Events behind a donation or a membership never carry one, whoever lists them.
NEVER_JOIN_HOME = re.compile(r"(?i)entheo\.?community")
NEVER_JOIN_TAGS = {"members", "members-only", "member", "private", "closed"}
NEVER_JOIN_WORDS = re.compile(r"(?i)\b(?:closed|private|members[ -]only)\s+(?:\w+\s+)?(?:meeting|group|gathering|event|circle|session)s?\b")


# ─────────────────────────────────────────────────────────────────────────── front matter (a YAML subset) ──

def _scalar(raw: str, where: str):
    s = raw.strip()
    if not s:
        return ""
    if s[0] == '"':
        m = re.match(r'^"((?:[^"\\]|\\.)*)"\s*(#.*)?$', s)
        if not m:
            raise EventError(where, f"unclosed double quote in {raw.strip()!r}")
        return re.sub(r'\\(.)', lambda x: {"n": "\n", "t": "\t"}.get(x.group(1), x.group(1)), m.group(1))
    if s[0] == "'":
        m = re.match(r"^'((?:[^']|'')*)'\s*(#.*)?$", s)
        if not m:
            raise EventError(where, f"unclosed single quote in {raw.strip()!r}")
        return m.group(1).replace("''", "'")
    if s[0] == "[":
        if not s.endswith("]"):
            raise EventError(where, f"a list must end with ] in {raw.strip()!r}")
        inner, items, cur, q = s[1:-1], [], "", None
        for ch in inner:
            if q:
                cur += ch
                if ch == q:
                    q = None
            elif ch in "\"'":
                q = ch
                cur += ch
            elif ch == ",":
                items.append(cur)
                cur = ""
            else:
                cur += ch
        if cur.strip():
            items.append(cur)
        return [_scalar(i, where) for i in items if i.strip()]
    s = re.sub(r"\s+#.*$", "", s)
    if s in ("true", "false"):
        return s == "true"
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    return s


def parse_front_matter(text: str, where: str) -> tuple[dict, str]:
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        raise EventError(where, 'the file must start with a line "---" and the front matter')
    end = text.find("\n---", 3)
    if end < 0 or text[end + 4:end + 5] not in ("\n", ""):
        raise EventError(where, 'the front matter must end with a line "---"')
    head, body = text[4:end], text[end + 5:]
    data: dict = {}
    key = None
    for n, line in enumerate(head.split("\n"), start=2):
        at = f"{where} line {n}"
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        item = re.match(r"^\s*-\s+(.*)$", line)
        if item:
            if key is None or not isinstance(data.get(key), list):
                raise EventError(at, "a list item with no list above it")
            data[key].append(_scalar(item.group(1), at))
            continue
        m = re.match(r"^([a-z_]+):(?:\s+(.*))?$", line)
        if not m:
            raise EventError(at, f'expected "name: value", found {line.strip()!r}')
        key = m.group(1)
        if key in data:
            raise EventError(at, f"{key!r} appears twice")
        val = m.group(2)
        data[key] = [] if val is None or not val.strip() else _scalar(val, at)
    return data, body.lstrip("\n")


# ─────────────────────────────────────────────────────────────────────────────────────── times and rules ──

def parse_when(v, where: str, field: str) -> dt.datetime | dt.date:
    s = str(v).strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return dt.date.fromisoformat(s)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?", s):
            return dt.datetime.fromisoformat(s.replace(" ", "T"))
    except ValueError as e:
        raise EventError(where, f"{field}: {s!r} is not a real date or time ({e})")
    raise EventError(where, f"{field}: {s!r} must look like 2026-12-20T10:30 (local time) or 2026-12-20")


WEEKDAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
RR_KEYS = {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "BYMONTHDAY", "BYMONTH", "WKST"}


def parse_rrule(s: str, where: str) -> dict:
    """The subset of RFC 5545 rules this calendar supports, checked."""
    rule: dict = {}
    for part in str(s).strip().removeprefix("RRULE:").split(";"):
        if not part:
            continue
        if "=" not in part:
            raise EventError(where, f"repeat: {part!r} is not NAME=VALUE")
        k, v = part.split("=", 1)
        k = k.upper()
        if k not in RR_KEYS:
            raise EventError(where, f"repeat: {k} is not supported here (supported: {', '.join(sorted(RR_KEYS))})")
        rule[k] = v
    freq = rule.get("FREQ")
    if freq not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY"):
        raise EventError(where, "repeat: FREQ must be DAILY, WEEKLY, MONTHLY or YEARLY")
    out: dict = {"FREQ": freq, "INTERVAL": 1}
    if "INTERVAL" in rule:
        if not rule["INTERVAL"].isdigit() or int(rule["INTERVAL"]) < 1:
            raise EventError(where, "repeat: INTERVAL must be a whole number from 1")
        out["INTERVAL"] = int(rule["INTERVAL"])
    if "COUNT" in rule and "UNTIL" in rule:
        raise EventError(where, "repeat: use COUNT or UNTIL, not both")
    if "COUNT" in rule:
        if not rule["COUNT"].isdigit() or int(rule["COUNT"]) < 1:
            raise EventError(where, "repeat: COUNT must be a whole number from 1")
        out["COUNT"] = int(rule["COUNT"])
    if "UNTIL" in rule:
        u = rule["UNTIL"]
        if re.fullmatch(r"\d{8}T\d{6}Z", u):
            out["UNTIL"] = dt.datetime.strptime(u, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        elif re.fullmatch(r"\d{8}", u):
            out["UNTIL"] = dt.datetime.strptime(u, "%Y%m%d").date()
        elif re.fullmatch(r"\d{8}T\d{6}", u):
            out["UNTIL"] = dt.datetime.strptime(u, "%Y%m%dT%H%M%S")
        else:
            raise EventError(where, f"repeat: UNTIL={u} must be 20261231, 20261231T235959 or 20261231T235959Z")
    if "BYDAY" in rule:
        days = []
        for d in rule["BYDAY"].split(","):
            m = re.fullmatch(r"([+-]?\d{1,2})?(MO|TU|WE|TH|FR|SA|SU)", d.strip())
            if not m:
                raise EventError(where, f"repeat: BYDAY value {d!r} is not like WE, 1FR or -1FR")
            n = int(m.group(1)) if m.group(1) else None
            if n is not None and (n == 0 or abs(n) > 5 or freq not in ("MONTHLY",)):
                raise EventError(where, f"repeat: BYDAY {d} (a numbered weekday) is supported only with FREQ=MONTHLY")
            days.append((n, WEEKDAYS.index(m.group(2))))
        if not days:
            raise EventError(where, "repeat: BYDAY is empty")
        out["BYDAY"] = days
    if "BYMONTHDAY" in rule:
        try:
            md = [int(x) for x in rule["BYMONTHDAY"].split(",")]
        except ValueError:
            raise EventError(where, "repeat: BYMONTHDAY must be numbers such as 1,15 or -1")
        if any(x == 0 or abs(x) > 31 for x in md) or freq != "MONTHLY":
            raise EventError(where, "repeat: BYMONTHDAY takes 1..31 or -1..-31, with FREQ=MONTHLY")
        out["BYMONTHDAY"] = md
    if "BYMONTH" in rule:
        try:
            out["BYMONTH"] = [int(x) for x in rule["BYMONTH"].split(",")]
        except ValueError:
            raise EventError(where, "repeat: BYMONTH must be numbers 1..12")
        if any(not 1 <= x <= 12 for x in out["BYMONTH"]):
            raise EventError(where, "repeat: BYMONTH must be numbers 1..12")
    if "WKST" in rule:
        if rule["WKST"] not in WEEKDAYS:
            raise EventError(where, "repeat: WKST must be a weekday such as MO or SU")
        out["WKST"] = WEEKDAYS.index(rule["WKST"])
    if freq == "YEARLY" and ("BYDAY" in out or "BYMONTHDAY" in out):
        raise EventError(where, "repeat: FREQ=YEARLY here repeats on the start's own date only (no BYDAY or BYMONTHDAY)")
    return out


def rrule_text(rule: dict, tz: ZoneInfo, all_day: bool) -> str:
    """The rule as RFC 5545 wants it: UNTIL in UTC when the start has a zone."""
    parts = [f"FREQ={rule['FREQ']}"]
    if rule.get("INTERVAL", 1) != 1:
        parts.append(f"INTERVAL={rule['INTERVAL']}")
    if "COUNT" in rule:
        parts.append(f"COUNT={rule['COUNT']}")
    if "UNTIL" in rule:
        u = rule["UNTIL"]
        if all_day:
            d = u.astimezone(tz).date() if isinstance(u, dt.datetime) and u.tzinfo else (u.date() if isinstance(u, dt.datetime) else u)
            parts.append("UNTIL=" + d.strftime("%Y%m%d"))
        else:
            if isinstance(u, dt.datetime) and u.tzinfo:
                uu = u
            elif isinstance(u, dt.datetime):
                uu = u.replace(tzinfo=tz).astimezone(UTC)
            else:
                uu = dt.datetime.combine(u, dt.time(23, 59, 59)).replace(tzinfo=tz).astimezone(UTC)
            parts.append("UNTIL=" + uu.strftime("%Y%m%dT%H%M%SZ"))
    if "BYMONTH" in rule:
        parts.append("BYMONTH=" + ",".join(str(m) for m in rule["BYMONTH"]))
    if "BYMONTHDAY" in rule:
        parts.append("BYMONTHDAY=" + ",".join(str(m) for m in rule["BYMONTHDAY"]))
    if "BYDAY" in rule:
        parts.append("BYDAY=" + ",".join((str(n) if n else "") + WEEKDAYS[w] for n, w in rule["BYDAY"]))
    if "WKST" in rule:
        parts.append("WKST=" + WEEKDAYS[rule["WKST"]])
    return ";".join(parts)


def _month_days(y: int, m: int) -> int:
    return ((dt.date(y + (m == 12), m % 12 + 1, 1)) - dt.date(y, m, 1)).days


def _nth_weekday(y: int, m: int, n: int, wd: int) -> dt.date | None:
    if n > 0:
        first = dt.date(y, m, 1)
        d = first + dt.timedelta(days=(wd - first.weekday()) % 7 + 7 * (n - 1))
    else:
        last = dt.date(y, m, _month_days(y, m))
        d = last - dt.timedelta(days=(last.weekday() - wd) % 7 + 7 * (-n - 1))
    return d if d.month == m else None


def local_starts(start, rule: dict | None, limit_date: dt.date, tz: ZoneInfo):
    """Yield every local start (naive datetime, or date for all-day) from `start` up to `limit_date`, rule applied.
    COUNT and UNTIL are honoured here; EXDATE is the caller's."""
    all_day = not isinstance(start, dt.datetime)
    if not rule:
        yield start
        return
    d0 = start if all_day else start.date()
    tod = None if all_day else start.time()
    count = 0
    until = rule.get("UNTIL")

    def done(cand) -> bool:
        if until is None:
            return False
        if isinstance(until, dt.datetime) and until.tzinfo:
            if all_day:
                return cand > until.astimezone(tz).date()
            return cand.replace(tzinfo=tz).astimezone(UTC) > until
        if isinstance(until, dt.datetime):
            return (cand if not all_day else dt.datetime.combine(cand, dt.time())) > until
        return (cand if all_day else cand.date()) > until

    def make(day: dt.date):
        return day if all_day else dt.datetime.combine(day, tod)

    freq, step = rule["FREQ"], rule.get("INTERVAL", 1)
    bymonth = rule.get("BYMONTH")
    # The start itself always counts as the first occurrence (RFC 5545, section 3.8.5.3).
    yield make(d0)
    count = 1
    if rule.get("COUNT") == 1:
        return

    def emit(days):
        nonlocal count
        for day in sorted(set(days)):
            if day <= d0 or (bymonth and day.month not in bymonth):
                continue
            cand = make(day)
            if done(cand):
                return False
            if day > limit_date:
                return False
            yield_list.append(cand)
            count += 1
            if "COUNT" in rule and count >= rule["COUNT"]:
                return False
        return True

    i = 0
    while True:
        yield_list: list = []
        if freq == "DAILY":
            day = d0 + dt.timedelta(days=i * step)
            ok_days = [day] if not rule.get("BYDAY") or day.weekday() in [w for _, w in rule["BYDAY"]] else []
            cont = emit(ok_days)
            if day > limit_date:
                cont = False
        elif freq == "WEEKLY":
            wkst = rule.get("WKST", 0)
            week0 = d0 - dt.timedelta(days=(d0.weekday() - wkst) % 7)
            week = week0 + dt.timedelta(weeks=i * step)
            wds = [w for _, w in rule.get("BYDAY", [])] or [d0.weekday()]
            cont = emit([week + dt.timedelta(days=(w - wkst) % 7) for w in wds])
            if week > limit_date:
                cont = False
        elif freq == "MONTHLY":
            mi = d0.month - 1 + i * step
            y, m = d0.year + mi // 12, mi % 12 + 1
            days = []
            if rule.get("BYDAY"):
                for n, w in rule["BYDAY"]:
                    if n is None:
                        days += [dt.date(y, m, k) for k in range(1, _month_days(y, m) + 1) if dt.date(y, m, k).weekday() == w]
                    else:
                        hit = _nth_weekday(y, m, n, w)
                        if hit:
                            days.append(hit)
            elif rule.get("BYMONTHDAY"):
                md = _month_days(y, m)
                for k in rule["BYMONTHDAY"]:
                    kk = k if k > 0 else md + 1 + k
                    if 1 <= kk <= md:
                        days.append(dt.date(y, m, kk))
            elif d0.day <= _month_days(y, m):
                days.append(dt.date(y, m, d0.day))
            cont = emit(days)
            if dt.date(y, m, 1) > limit_date:
                cont = False
        else:  # YEARLY on the start's own date
            y = d0.year + i * step
            days = [dt.date(y, d0.month, d0.day)] if d0.day <= _month_days(y, d0.month) else []
            cont = emit(days)
            if dt.date(y, 1, 1) > limit_date:
                cont = False
        yield from yield_list
        if cont is False:
            return
        i += 1
        if i > 20000:
            return


# ─────────────────────────────────────────────────────────────────────────────────────────────── events ──

class Event:
    def __init__(self, path: str, rel: str, data: dict, body: str, cfg: dict):
        self.path, self.rel, self.data, self.body = path, rel, data, body
        self.uid: str = data["uid"]
        self.title: str = data["title"]
        self.tzid: str = data.get("timezone") or cfg["default_timezone"]
        self.tz = ZoneInfo(self.tzid)
        self.start = data["_start"]
        self.end = data["_end"]
        self.all_day = not isinstance(self.start, dt.datetime)
        self.rule = data.get("_rule")
        self.excepts = data.get("_except", [])
        self.where: str = data["where"]
        self.online = self.where.strip().lower() == "online"
        self.summary: str = data["summary"]
        self.tags: list[str] = data.get("tags", [])
        self.status: str = data.get("status", "confirmed")
        self.updated: dt.date = data.get("_updated") or data["_source_read"]
        self.sequence: int = data.get("sequence", 0)
        # The public meeting's own link, checked by _check_join; a cancelled meeting shows none.
        self.join: str | None = data.get("join_url") if self.status != "cancelled" else None
        if self.join:
            self.updated = max(self.updated, data["_join_read"])
        # A private lane's own link, checked by _check_private; it is never in a public calendar.
        if cfg["lane"] == "private" and data.get("member_join_url") and self.status != "cancelled":
            self.join = data["member_join_url"]
            self.updated = max(self.updated, data["_member_join_given_on"])

    @property
    def duration(self) -> dt.timedelta:
        if self.all_day:
            return (self.end - self.start) + dt.timedelta(days=1)
        return self.end - self.start

    def occurrences(self, frm: dt.datetime, to: dt.datetime) -> list[tuple]:
        """(local start, start UTC, end UTC) of every occurrence that overlaps [frm, to)."""
        out = []
        ex = set(self.excepts)
        for ls in local_starts(self.start, self.rule, to.date() + dt.timedelta(days=2), self.tz):
            if ls in ex:
                continue
            if self.all_day:
                s = dt.datetime.combine(ls, dt.time()).replace(tzinfo=self.tz)
                e = dt.datetime.combine(ls + self.duration, dt.time()).replace(tzinfo=self.tz)
            else:
                s = ls.replace(tzinfo=self.tz)
                e = (ls + self.duration).replace(tzinfo=self.tz)
            su, eu = s.astimezone(UTC), e.astimezone(UTC)
            if eu <= frm:
                continue
            if su >= to:
                break
            out.append((ls, su, eu))
        return out


PRIVATE_HERE = ("this is a private lane's event, in a public calendar. Do not commit it. If it is committed already, "
                "tell the home's keeper: a public repository's history can be read (PRIVATE-LANE.md, \"If something slipped\")")


def _check_text(cfg, where, field, value):
    for pat, what in cfg["_forbid"]:
        m = pat.search(value)
        if m:
            raise EventError(where, f"{field} carries {what} ({m.group(0)[:3]}…): this calendar never publishes one. "
                                    "Link to the community's own page in more_url instead.")


def _check_join(data: dict, rel: str, cfg: dict, body: str = ""):
    """The one exception, kept as narrow as it was given: every condition, or no link."""
    have = [k for k in JOIN_FIELDS if k in data]
    if not have:
        return
    if "join_url" not in data:
        raise EventError(rel, f"{have[0]} is only for an event with a join_url")
    if not cfg["join_links"]:
        raise EventError(rel, "join_url: this calendar publishes no join link (calendar.toml, [privacy] join_links)")
    for k in ("join_source", "join_read"):
        if not data.get(k):
            raise EventError(rel, f"join_url needs {k} ({SCHEMA[k][2]})")
    if data.get("open_to_public") is not True:
        raise EventError(rel, f"join_url needs open_to_public: true ({SCHEMA['open_to_public'][2]})")
    for pat, what in cfg["_forbid"][len(DEFAULT_FORBID):]:
        if pat.search(data["join_url"]):
            raise EventError(rel, f"join_url carries {what}")
    if data["_join_read"] > dt.date.today() + dt.timedelta(days=1):
        raise EventError(rel, "join_read is a day that has not come yet")
    if data.get("ticketing_url"):
        raise EventError(rel, "join_url: an event with a ticketing_url (register or give) never carries a join link")
    if NEVER_JOIN_TAGS & set(data.get("tags", [])):
        raise EventError(rel, "join_url: a members-only, private or closed event never carries a join link")
    if any(NEVER_JOIN_WORDS.search(t) for t in (str(data.get("title", "")), str(data.get("summary", "")), body)):
        raise EventError(rel, "join_url: the event's own words call it closed, private or members-only: no join link")
    if any(NEVER_JOIN_HOME.search(re.sub(r"[\s-]", "", str(data.get(k, "")))) for k in
           ("uid", "title", "summary", "more_url", "source", "source_note", "join_source")):
        raise EventError(rel, "join_url: Entheo Community's events are behind a donation and never carry a join link")


def _check_private(data: dict, rel: str, cfg: dict):
    """A private lane's event: marked twice, and a way in only when it was given for this."""
    if not data["uid"].startswith(PRIVATE_UID):
        raise EventError(rel, f"uid must begin {PRIVATE_UID!r} in a private lane, so a copied file is known for what it is")
    if any(k in data for k in JOIN_FIELDS):
        raise EventError(rel, "a public meeting's own link belongs on the public calendar, not in the private lane")
    if any(k in data for k in ("sync", "sync_key")):
        raise EventError(rel, "a private lane follows no feed: each file is written by hand")
    if str(data.get("public_uid", "")).startswith(PRIVATE_UID):
        raise EventError(rel, "public_uid is the public calendar's uid, never a private one")
    have = [k for k in ("member_join_url", "member_join_given_by", "member_join_given_on") if data.get(k)]
    if not have:
        return
    if len(have) < 3:
        raise EventError(rel, "member_join_url, member_join_given_by and member_join_given_on go together, or none of them")
    if not cfg["member_links"]:
        raise EventError(rel, "member_join_url: this lane holds no members' link (calendar.toml, [privacy] member_links)")
    if data["_member_join_given_on"] > dt.date.today() + dt.timedelta(days=1):
        raise EventError(rel, "member_join_given_on is a day that has not come yet")
    if data.get("ticketing_url"):
        raise EventError(rel, "member_join_url: an event with a ticketing_url (register or give) sends its own link")
    if any(NEVER_JOIN_HOME.search(re.sub(r"[\s-]", "", str(data.get(k, "")))) for k in
           ("uid", "title", "summary", "more_url", "source", "source_note")):
        raise EventError(rel, "member_join_url: Entheo Community's events are behind a donation and never carry a join link")


def validate(path: str, rel: str, cfg: dict, root: str) -> Event:
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    data, body = parse_front_matter(text, rel)
    private = cfg["lane"] == "private"
    if not private and (any(k in PRIVATE_SCHEMA for k in data) or str(data.get("uid", "")).startswith(PRIVATE_UID)):
        raise EventError(rel, PRIVATE_HERE)
    schema = SCHEMA | PRIVATE_SCHEMA if private else SCHEMA
    for k in data:
        if k not in schema:
            raise EventError(rel, f"unknown field {k!r} (known: {', '.join(schema)})")
    for k, (kind, req, _) in schema.items():
        if req and (k not in data or data[k] in ("", [], None)):
            raise EventError(rel, f"{k!r} is required ({schema[k][2]})")
    for k, v in list(data.items()):
        kind = schema[k][0]
        if kind in ("str", "uid") and not isinstance(v, str):
            data[k] = v = str(v)
        if kind == "uid" and not UID_RE.match(v):
            raise EventError(rel, f"uid {v!r}: use 3 to 91 lowercase letters, digits and hyphens")
        elif kind == "str":
            if "\n" in v and k != "summary":
                raise EventError(rel, f"{k} must be one line")
            if len(v) > (400 if k == "summary" else 200):
                raise EventError(rel, f"{k} is too long ({len(v)} characters)")
            if k in ("title", "where", "summary", "flyer_alt", "source_note", "who", "member_join_given_by"):
                _check_text(cfg, rel, k, v)
        elif kind == "url":
            if not isinstance(v, str) or not re.match(r"^https?://[^\s/$.?#][^\s]*$", v):
                raise EventError(rel, f"{k} must be a web address starting https://")
            _check_text(cfg, rel, k, v)
        elif kind == "join":
            if not isinstance(v, str) or not JOIN_ROOM.match(v):
                raise EventError(rel, f"{k} must be a meeting's own room, https://…, as its community publishes it: "
                                      "no group chat, registration page, personal link or added words")
        elif kind == "source":
            if not isinstance(v, str) or not v.strip():
                raise EventError(rel, "source is required")
            if "://" in v:
                if not re.match(r"^https?://[^\s/$.?#][^\s]*$", v):
                    raise EventError(rel, "source must be a web address starting https://, or the calendar's name in words")
            elif "\n" in v or len(v) > 200:
                raise EventError(rel, "source in words must be one short line")
            _check_text(cfg, rel, k, v)
        elif kind == "tz":
            try:
                ZoneInfo(str(v))
            except (ZoneInfoNotFoundError, ValueError):
                raise EventError(rel, f"timezone {v!r} is not an IANA zone such as America/New_York")
        elif kind == "tags":
            if not isinstance(v, list) or not all(isinstance(t, str) and TAG_RE.match(t) for t in v):
                raise EventError(rel, "tags must be a list of short lowercase words: [online, meeting]")
        elif kind == "list":
            # "body" is the text under the front matter: no field of the schema, but `keep` may name it (SCHEMA.md), and
            # the sync leaves that text alone when it does.
            if not isinstance(v, list) or not all(isinstance(t, str) and (t in SCHEMA or (k == "keep" and t == "body")) for t in v):
                raise EventError(rel, f"{k} must list field names from the schema")
        elif kind == "lane" and v != "private":
            raise EventError(rel, f"{k} must be private in a private lane")
        elif kind == "status" and v not in STATUSES:
            raise EventError(rel, f"status must be one of {', '.join(STATUSES)}")
        elif kind == "int" and (not isinstance(v, int) or v < 0):
            raise EventError(rel, f"{k} must be a whole number from 0")
        elif kind == "bool" and not isinstance(v, bool):
            raise EventError(rel, f"{k} must be true or false")
        elif kind == "date":
            w = parse_when(v, rel, k)
            if isinstance(w, dt.datetime):
                raise EventError(rel, f"{k} must be a date such as 2026-12-17")
            data["_" + k] = w
        elif kind == "path":
            p = os.path.normpath(os.path.join(root, str(v)))
            if not str(v).startswith("assets/") or not p.startswith(os.path.join(root, "assets")):
                raise EventError(rel, f"{k} must be a file in assets/")
            if not os.path.isfile(p):
                raise EventError(rel, f"{k}: {v} does not exist")
            if not re.search(r"\.(jpe?g|png|webp|gif|svg|avif)$", str(v), re.I):
                raise EventError(rel, f"{k} must be an image (.jpg, .png, .webp, .gif, .svg or .avif)")
    if private:
        _check_private(data, rel, cfg)
    _check_join(data, rel, cfg, body)
    # Everything else above the text, comments included: join_url's own value is the only thing taken out first.
    head = text.replace("\r\n", "\n")[4:].split("\n---", 1)[0]
    for k in ("join_url", "member_join_url"):
        if data.get(k):
            head = re.sub(r"(?m)^(" + k + r":\s*[\"']?)" + re.escape(data[k]), r"\1", head)
    # (Not the phone pattern: a date, a sync_key and the like are runs of digits too. Each field was read for it above.)
    _check_text({"_forbid": [f for f in cfg["_forbid"] if f[1] != "a phone number"]}, rel, "the front matter", head)
    if data.get("flyer") and not data.get("flyer_alt"):
        raise EventError(rel, "flyer_alt is required with a flyer: say what the flyer shows")
    start = parse_when(data["start"], rel, "start")
    end = parse_when(data["end"], rel, "end")
    if type(start) is not type(end):
        raise EventError(rel, "start and end must both be dates (all day) or both be times")
    if isinstance(start, dt.datetime) and end <= start:
        raise EventError(rel, "end must be after start")
    if not isinstance(start, dt.datetime) and end < start:
        raise EventError(rel, "end (the last day) must not be before start")
    data["_start"], data["_end"] = start, end
    tzid = data.get("timezone") or cfg["default_timezone"]
    tz = ZoneInfo(tzid)
    if isinstance(start, dt.datetime):
        # A local time that never happens (the hour skipped when clocks go forward) is refused.
        back = start.replace(tzinfo=tz).astimezone(UTC).astimezone(tz).replace(tzinfo=None)
        if back != start:
            raise EventError(rel, f"start {start:%Y-%m-%dT%H:%M} does not exist in {tzid} (clocks change then)")
    if data.get("repeat"):
        data["_rule"] = parse_rrule(data["repeat"], rel)
    ex = data.get("except", [])
    if ex and not isinstance(ex, list):
        ex = [ex]
    data["_except"] = []
    for x in ex:
        w = parse_when(x, rel, "except")
        if type(w) is not type(start):
            raise EventError(rel, "each except must be like start (a time when start is a time)")
        data["_except"].append(w)
    if ex and not data.get("repeat"):
        raise EventError(rel, "except is only for an event that repeats")
    if data.get("_updated") and data["_updated"] < data["_source_read"] - dt.timedelta(days=36500):
        raise EventError(rel, "updated looks wrong")
    # The file's place says its first day: events/2026/2026-12-20-weekly-assembly.md
    name = os.path.basename(rel)
    m = FILE_RE.match(name)
    first = start if not isinstance(start, dt.datetime) else start.date()
    if not m:
        raise EventError(rel, "name the file YYYY-MM-DD-words.md, after the event's first day")
    if (int(m.group(1)), int(m.group(2)), int(m.group(3))) != (first.year, first.month, first.day):
        raise EventError(rel, f"the file's date must be the start's date, {first.isoformat()}")
    if os.path.basename(os.path.dirname(rel)) != f"{first.year:04d}":
        raise EventError(rel, f"put the file in events/{first.year:04d}/")
    _check_text(cfg, rel, "the text below the front matter", body)
    return Event(path, rel, data, body, cfg)


def load_events(root: str, cfg: dict) -> list[Event]:
    evdir = os.path.join(root, "events")
    events, errors, seen = [], [], {}
    for dirpath, dirnames, files in os.walk(evdir):
        dirnames[:] = sorted(d for d in dirnames if d not in ("retired", "drafts"))
        for f in sorted(files):
            if not f.endswith(".md") or f.upper() == "README.MD":
                continue
            path = os.path.join(dirpath, f)
            rel = os.path.relpath(path, root)
            try:
                ev = validate(path, rel, cfg, root)
                if ev.uid in seen:
                    raise EventError(rel, f"uid {ev.uid!r} is already used by {seen[ev.uid]}")
                seen[ev.uid] = rel
                events.append(ev)
            except EventError as e:
                errors.append(str(e))
    if errors:
        raise SystemExit("The calendar was not built. Fix these event files:\n  " + "\n  ".join(errors))
    return events


def load_config(root: str) -> dict:
    p = os.path.join(root, "calendar.toml")
    try:
        with open(p, "rb") as fh:
            raw = tomllib.load(fh)
    except FileNotFoundError:
        raise SystemExit("calendar.toml is missing: copy it from the template and fill it in")
    except tomllib.TOMLDecodeError as e:
        raise SystemExit(f"calendar.toml: {e}")
    c = raw.get("calendar", {})
    need = ["name", "home", "base_url", "default_timezone", "id_domain", "storage_prefix"]
    missing = [k for k in need if not c.get(k)]
    if missing:
        raise SystemExit("calendar.toml: [calendar] needs " + ", ".join(missing))
    if not c["base_url"].endswith("/"):
        c["base_url"] += "/"
    try:
        ZoneInfo(c["default_timezone"])
    except Exception:
        raise SystemExit(f"calendar.toml: default_timezone {c['default_timezone']!r} is not an IANA zone")
    c.setdefault("language", "en")
    c.setdefault("description", f"Events of {c['home']}.")
    c.setdefault("join_note", "")
    c.setdefault("theme_key", "")
    c["window"] = raw.get("window", {})
    c["window"].setdefault("past_days", 7)
    c["window"].setdefault("future_days", 400)
    c["words"] = raw.get("words", {})
    c["links"] = raw.get("links", [])
    c["neighbours"] = raw.get("neighbours", [])
    c["site"] = raw.get("site", {})
    c["site"].setdefault("mode", "own")
    if c["site"]["mode"] not in ("own", "kit", "copy"):
        raise SystemExit("calendar.toml: [site] mode must be own, kit or copy")
    for n in c["neighbours"]:
        if not (n.get("name") and str(n.get("url", "")).startswith("https://")):
            raise SystemExit("calendar.toml: each [[neighbours]] needs a name and an https:// url")
    forbid = list(DEFAULT_FORBID) + [(p, "a word this calendar never publishes") for p in raw.get("privacy", {}).get("forbid", [])]
    c["_forbid"] = [(re.compile(p), what) for p, what in forbid]
    c["join_links"] = raw.get("privacy", {}).get("join_links", False) is True
    c["lane"] = raw.get("privacy", {}).get("lane", "public")
    if c["lane"] not in ("public", "private"):
        raise SystemExit('calendar.toml: [privacy] lane must be "public" or "private"')
    c["member_links"] = raw.get("privacy", {}).get("member_links", False) is True
    if c["lane"] == "private" and c["join_links"]:
        raise SystemExit("calendar.toml: join_links is for a public calendar; a private lane uses member_links")
    if c["lane"] == "public" and c["member_links"]:
        raise SystemExit("calendar.toml: member_links is for a private lane, never for a public calendar")
    c["_raw"] = raw
    return c


# ────────────────────────────────────────────────────────────────────────────────────────── iCalendar out ──

def ics_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\n").replace("\n", "\\n")


def ics_fold(line: str) -> str:
    """Fold at 75 octets, never inside a UTF-8 character (RFC 5545 3.1)."""
    b = line.encode("utf-8")
    if len(b) <= 75:
        return line
    parts, cur, size, first = [], "", 0, True
    for ch in line:
        n = len(ch.encode("utf-8"))
        lim = 75 if first else 74
        if size + n > lim:
            parts.append(cur)
            cur, size, first = ch, n, False
        else:
            cur += ch
            size += n
    parts.append(cur)
    return "\r\n ".join(parts)


def _fmt_local(v) -> str:
    return v.strftime("%Y%m%d") if not isinstance(v, dt.datetime) else v.strftime("%Y%m%dT%H%M%S")


def _offset(td: dt.timedelta) -> str:
    total = int(td.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{sign}{h:02d}{m:02d}" + (f"{s:02d}" if s else "")


def _transitions(tz: ZoneInfo, y0: int, y1: int):
    """Every change of UTC offset in [y0, y1], found by stepping a day at a time and halving to the second."""
    out = []
    t = dt.datetime(y0, 1, 1, tzinfo=UTC)
    end = dt.datetime(y1 + 1, 1, 1, tzinfo=UTC)
    prev = t.astimezone(tz).utcoffset()
    while t < end:
        n = t + dt.timedelta(days=1)
        off = n.astimezone(tz).utcoffset()
        if off != prev:
            lo, hi = t, n
            while (hi - lo) > dt.timedelta(seconds=1):
                mid = lo + (hi - lo) / 2
                if mid.astimezone(tz).utcoffset() == prev:
                    lo = mid
                else:
                    hi = mid
            hi = hi.replace(microsecond=0)
            after = hi.astimezone(tz)
            out.append((hi, prev, off, after.tzname() or "", bool(after.dst())))
            prev = off
        t = n
    return out


def vtimezone(tzid: str, y0: int, y1: int) -> list[str]:
    tz = ZoneInfo(tzid)
    lines = ["BEGIN:VTIMEZONE", f"TZID:{tzid}", f"X-LIC-LOCATION:{tzid}"]
    trans = _transitions(tz, y0, y1)
    if not trans:
        probe = dt.datetime(y0, 7, 1, tzinfo=UTC).astimezone(tz)
        off = _offset(probe.utcoffset())
        lines += ["BEGIN:STANDARD", f"TZOFFSETFROM:{off}", f"TZOFFSETTO:{off}", f"TZNAME:{probe.tzname()}",
                  "DTSTART:19700101T000000", "END:STANDARD", "END:VTIMEZONE"]
        return lines
    # Try one yearly rule per kind (the usual case); fall back to one observance per change.
    groups: dict[bool, list] = {True: [], False: []}
    for tr in trans:
        groups[tr[4]].append(tr)
    rules = {}
    for kind, trs in groups.items():
        if not trs:
            continue
        sig = set()
        for at, frm, to, name, _ in trs:
            local = (at + frm).replace(tzinfo=None)
            d = local.date()
            n = (d.day - 1) // 7 + 1
            last = d.day + 7 > _month_days(d.year, d.month)
            sig.add((local.month, local.weekday(), local.time(), frm, to, name, n, last))
        months = {s[0] for s in sig}
        if len(months) != 1 or len({(s[1], s[2], s[3], s[4], s[5]) for s in sig}) != 1:
            rules = None
            break
        ns = {s[6] for s in sig}
        lasts = {s[7] for s in sig}
        if len(ns) == 1:
            byday = f"{ns.pop()}{WEEKDAYS[next(iter(sig))[1]]}"
        elif lasts == {True}:
            byday = f"-1{WEEKDAYS[next(iter(sig))[1]]}"
        else:
            rules = None
            break
        rules[kind] = (trs[0], next(iter(months)), byday)
    if rules is not None and len(trans) >= 2:
        for kind in (False, True):
            if kind not in rules:
                continue
            (at, frm, to, name, _), month, byday = rules[kind]
            tag = "DAYLIGHT" if kind else "STANDARD"
            local = (at + frm).replace(tzinfo=None)
            lines += [f"BEGIN:{tag}", f"TZOFFSETFROM:{_offset(frm)}", f"TZOFFSETTO:{_offset(to)}", f"TZNAME:{name}",
                      f"DTSTART:{local.strftime('%Y%m%dT%H%M%S')}", f"RRULE:FREQ=YEARLY;BYMONTH={month};BYDAY={byday}",
                      f"END:{tag}"]
    else:
        for at, frm, to, name, isdst in trans:
            tag = "DAYLIGHT" if isdst else "STANDARD"
            local = (at + frm).replace(tzinfo=None)
            lines += [f"BEGIN:{tag}", f"TZOFFSETFROM:{_offset(frm)}", f"TZOFFSETTO:{_offset(to)}", f"TZNAME:{name}",
                      f"DTSTART:{local.strftime('%Y%m%dT%H%M%S')}", f"END:{tag}"]
    lines.append("END:VTIMEZONE")
    return lines


def plain_body(md: str) -> str:
    t = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r"\1 (\2)", md)
    t = re.sub(r"[*_`]{1,2}([^*_`]+)[*_`]{1,2}", r"\1", t)
    t = re.sub(r"^#+\s*", "", t, flags=re.M)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def event_description(ev: Event, cfg: dict) -> str:
    parts = [ev.summary.strip()]
    if cfg["lane"] == "private":
        parts.append(f"For: {ev.data['who'].strip()}\nPrivate: please do not pass this on.")
        if ev.join:
            parts.append(f"Join: {ev.join}\nFor this event's own people only.")
    elif ev.join:
        parts.append(f"{cfg['words'].get('join', 'Join')}: {ev.join}\n{join_credit(ev)}: {ev.data['join_source']}")
    b = plain_body(ev.body)
    if b:
        parts.append(b)
    if ev.data.get("ticketing_url"):
        parts.append(f"{cfg['words'].get('tickets', 'Register or give')}: {ev.data['ticketing_url']}")
    if ev.data.get("more_url"):
        parts.append(f"{cfg['words'].get('more', 'More, and how to join')}: {ev.data['more_url']}")
    if cfg["lane"] == "public":
        parts.append(f"{cfg['name']}: {event_url(ev, cfg)}")
    return "\n\n".join(parts)


def join_credit(ev: Event) -> str:
    """Whose page the link is from, and when it was read there: said beside every join link."""
    d = ev.data["_join_read"]
    return f"The link as {urllib.parse.urlsplit(ev.data['join_source']).netloc.removeprefix('www.')} publishes it, read {d.day} {d:%B %Y}"


def event_url(ev: Event, cfg: dict) -> str:
    if cfg["lane"] == "private":  # no page of its own anywhere: the community's public page, or the lane's base_url
        return ev.data.get("more_url") or cfg["base_url"]
    return f"{cfg['base_url']}e/{ev.uid}/"


def vevent(ev: Event, cfg: dict) -> list[str]:
    stamp = dt.datetime.combine(ev.updated, dt.time()).strftime("%Y%m%dT%H%M%SZ")
    L = ["BEGIN:VEVENT", f"UID:{ev.uid}.{cfg['id_domain']}", f"DTSTAMP:{stamp}", f"LAST-MODIFIED:{stamp}"]
    if ev.all_day:
        L += [f"DTSTART;VALUE=DATE:{_fmt_local(ev.start)}", f"DTEND;VALUE=DATE:{_fmt_local(ev.end + dt.timedelta(days=1))}"]
    else:
        L += [f"DTSTART;TZID={ev.tzid}:{_fmt_local(ev.start)}", f"DTEND;TZID={ev.tzid}:{_fmt_local(ev.end)}"]
    if ev.rule:
        L.append("RRULE:" + rrule_text(ev.rule, ev.tz, ev.all_day))
        if ev.excepts:
            if ev.all_day:
                L.append("EXDATE;VALUE=DATE:" + ",".join(_fmt_local(x) for x in ev.excepts))
            else:
                L.append(f"EXDATE;TZID={ev.tzid}:" + ",".join(_fmt_local(x) for x in ev.excepts))
    L.append("SUMMARY:" + ics_escape(ev.title))
    L.append("DESCRIPTION:" + ics_escape(event_description(ev, cfg)))
    L.append("LOCATION:" + ics_escape(cfg["words"].get("online", "Online") if ev.online else ev.where))
    L.append("URL:" + (ev.join or event_url(ev, cfg)))
    if ev.join:  # RFC 7986: the calendar apps that know it show a Join button
        L.append(f"CONFERENCE;VALUE=URI;FEATURE=AUDIO,VIDEO;LABEL=Join:{ev.join}")
    if ev.tags:
        L.append("CATEGORIES:" + ",".join(ics_escape(t) for t in ev.tags))
    L.append("STATUS:" + ev.status.upper())
    L.append(f"SEQUENCE:{ev.sequence}")
    if cfg["lane"] == "private":
        L.append("CLASS:PRIVATE")
    L.append("TRANSP:OPAQUE")
    L.append("END:VEVENT")
    return L


def vcalendar(events: list[Event], cfg: dict, name: str | None = None) -> str:
    years = [e.start.year for e in events] or [dt.date.today().year]
    y0, y1 = min(years) - 1, max(max(years), dt.date.today().year) + 3
    L = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:-//{cfg['home']}//{GENERATOR}//EN", "CALSCALE:GREGORIAN",
         "METHOD:PUBLISH", "X-WR-CALNAME:" + ics_escape(name or cfg["name"]),
         "X-WR-CALDESC:" + ics_escape(cfg["description"]), f"X-WR-TIMEZONE:{cfg['default_timezone']}",
         "REFRESH-INTERVAL;VALUE=DURATION:PT6H", "X-PUBLISHED-TTL:PT6H"]
    for tzid in sorted({e.tzid for e in events if not e.all_day}):
        L += vtimezone(tzid, y0, y1)
    for e in sorted(events, key=lambda e: (e.start.isoformat(), e.uid)):
        L += vevent(e, cfg)
    L.append("END:VCALENDAR")
    return "".join(ics_fold(x) + "\r\n" for x in L)


# ─────────────────────────────────────────────────────────────────────────────────────────── iCalendar in ──

def ics_unescape(v: str) -> str:
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), v)


def read_ics(text: str) -> list[dict]:
    """Every component, nested, as {"name", "props": [(name, params, value)], "children"}. Lenient on line ends."""
    text = re.sub(r"\r?\n[ \t]", "", text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n"))
    stack = [{"name": "ROOT", "props": [], "children": []}]
    for raw in text.split("\r\n"):
        if not raw:
            continue
        m = re.match(r'^([A-Za-z0-9-]+)((?:;[A-Za-z0-9-]+=(?:"[^"]*"|[^";:,]*)(?:,(?:"[^"]*"|[^";:,]*))*)*):(.*)$', raw)
        if not m:
            continue
        name, ptxt, value = m.group(1).upper(), m.group(2), m.group(3)
        params = {}
        for pm in re.finditer(r';([A-Za-z0-9-]+)=((?:"[^"]*"|[^";:,]*)(?:,(?:"[^"]*"|[^";:,]*))*)', ptxt):
            params[pm.group(1).upper()] = pm.group(2).strip('"')
        if name == "BEGIN":
            comp = {"name": value.upper(), "props": [], "children": []}
            stack[-1]["children"].append(comp)
            stack.append(comp)
        elif name == "END":
            if len(stack) > 1 and stack[-1]["name"] == value.upper():
                stack.pop()
        else:
            stack[-1]["props"].append((name, params, value))
    return stack[0]["children"]


def prop(comp: dict, name: str, default=None):
    for n, p, v in comp["props"]:
        if n == name:
            return (p, v)
    return default


def validate_ics_bytes(data: bytes, where: str) -> list[str]:
    """The rules that make a file import cleanly. Returns problems; empty means fine."""
    probs = []
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return [f"{where}: not UTF-8"]
    if not text.endswith("\r\n"):
        probs.append(f"{where}: the last line must end with CRLF")
    for n, line in enumerate(text.split("\r\n")[:-1], 1):
        if "\n" in line or "\r" in line:
            probs.append(f"{where} line {n}: a bare line feed (lines must end CRLF)")
        if len(line.encode("utf-8")) > 75:
            probs.append(f"{where} line {n}: {len(line.encode('utf-8'))} octets (at most 75; fold the line)")
    comps = read_ics(text)
    if len(comps) != 1 or comps[0]["name"] != "VCALENDAR":
        return probs + [f"{where}: must hold exactly one VCALENDAR"]
    cal = comps[0]
    if prop(cal, "VERSION", (None, ""))[1] != "2.0":
        probs.append(f"{where}: VERSION:2.0 is missing")
    if not prop(cal, "PRODID"):
        probs.append(f"{where}: PRODID is missing")
    tzids = {prop(c, "TZID", ({}, ""))[1] for c in cal["children"] if c["name"] == "VTIMEZONE"}
    for c in cal["children"]:
        if c["name"] == "VTIMEZONE":
            obs = [o for o in c["children"] if o["name"] in ("STANDARD", "DAYLIGHT")]
            if not obs:
                probs.append(f"{where}: VTIMEZONE {prop(c, 'TZID', ({}, '?'))[1]} has no STANDARD or DAYLIGHT")
            for o in obs:
                for need in ("DTSTART", "TZOFFSETFROM", "TZOFFSETTO"):
                    if not prop(o, need):
                        probs.append(f"{where}: an observance of {prop(c, 'TZID', ({}, '?'))[1]} lacks {need}")
    uids = set()
    for c in cal["children"]:
        if c["name"] != "VEVENT":
            continue
        uid = prop(c, "UID", ({}, ""))[1]
        if not uid:
            probs.append(f"{where}: a VEVENT has no UID")
        if uid in uids:
            probs.append(f"{where}: UID {uid} appears twice")
        uids.add(uid)
        stamp = prop(c, "DTSTAMP", ({}, ""))[1]
        if not re.fullmatch(r"\d{8}T\d{6}Z", stamp):
            probs.append(f"{where}: {uid}: DTSTAMP must be a UTC time")
        for key in ("DTSTART", "DTEND"):
            p = prop(c, key)
            if not p:
                if key == "DTSTART":
                    probs.append(f"{where}: {uid}: no DTSTART")
                continue
            params, val = p
            if params.get("VALUE") == "DATE":
                if not re.fullmatch(r"\d{8}", val):
                    probs.append(f"{where}: {uid}: {key} is not a date")
            elif not re.fullmatch(r"\d{8}T\d{6}Z?", val):
                probs.append(f"{where}: {uid}: {key} is not a date-time")
            if "TZID" in params and params["TZID"] not in tzids:
                probs.append(f"{where}: {uid}: {key} names TZID {params['TZID']} with no VTIMEZONE for it")
        rr = prop(c, "RRULE")
        if rr:
            try:
                rule = parse_rrule(rr[1], f"{where}: {uid}")
            except EventError as e:
                probs.append(str(e))
                rule = {}
            sp = prop(c, "DTSTART", ({}, ""))
            if "UNTIL" in rule and "TZID" in sp[0] and not (isinstance(rule["UNTIL"], dt.datetime) and rule["UNTIL"].tzinfo):
                probs.append(f"{where}: {uid}: UNTIL must be in UTC when DTSTART has a TZID")
    return probs


# ───────────────────────────────────────────────────────────────────────────────────────── Markdown (small) ──

def md_inline(s: str) -> str:
    s = html.escape(s, quote=False)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", lambda m: f'<a href="{html.escape(m.group(2))}">{m.group(1)}</a>', s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<em>\1</em>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return s


def md_to_html(md: str) -> str:
    """Paragraphs, line breaks, lists, ### headings, **bold**, *italic*, `code` and [links](https://…). Nothing raw."""
    out, para, items = [], [], []

    def flush():
        if para:
            # A single line break is a soft wrap, as in Markdown; two spaces at a line's end keep a break.
            out.append("<p>" + "".join(md_inline(x.rstrip()) + ("<br>" if x.endswith("  ") and i < len(para) - 1 else " ")
                                       for i, x in enumerate(para)).rstrip() + "</p>")
            para.clear()
        if items:
            out.append("<ul>" + "".join(f"<li>{md_inline(x)}</li>" for x in items) + "</ul>")
            items.clear()

    for line in md.replace("\r\n", "\n").split("\n"):
        st = line.strip()
        if not st:
            flush()
            continue
        h = re.match(r"^(#{2,4})\s+(.*)$", st)
        li = re.match(r"^[-*]\s+(.*)$", st)
        if h:
            flush()
            lvl = min(len(h.group(1)) + 1, 4)
            out.append(f"<h{lvl}>{md_inline(h.group(2))}</h{lvl}>")
        elif li:
            if para:
                flush()
            items.append(li.group(1))
        else:
            if items:
                flush()
            para.append(line.strip() + ("  " if line.endswith("  ") else ""))
    flush()
    return "\n".join(out)


# ───────────────────────────────────────────────────────────────────────────────────────────── the build ──

def city(tzid: str) -> str:
    return tzid.split("/")[-1].replace("_", " ")


def fmt_local_label(ls, ev: Event) -> str:
    if ev.all_day:
        return ls.strftime("%a %-d %b %Y")
    return ls.strftime("%a %-d %b %Y, %H:%M")


def feed_event(ev: Event, cfg: dict, frm: dt.datetime, to: dt.datetime, nxt: int = 6) -> dict:
    occ = ev.occurrences(frm, to)
    base = cfg["base_url"]
    d = {
        "uid": ev.uid,
        "title": ev.title,
        "summary": ev.summary,
        "body_markdown": ev.body.strip(),
        "body_html": md_to_html(ev.body),
        "start": ev.start.isoformat() if ev.all_day else ev.start.strftime("%Y-%m-%dT%H:%M:%S"),
        "end": ev.end.isoformat() if ev.all_day else ev.end.strftime("%Y-%m-%dT%H:%M:%S"),
        "all_day": ev.all_day,
        "timezone": ev.tzid,
        "repeat": rrule_text(ev.rule, ev.tz, ev.all_day) if ev.rule else None,
        "except": [x.isoformat() if ev.all_day else x.strftime("%Y-%m-%dT%H:%M:%S") for x in ev.excepts],
        "where": ev.where,
        "online": ev.online,
        "tags": ev.tags,
        "status": ev.status,
        "url": event_url(ev, cfg),
        "ics": f"{base}ics/{ev.uid}.ics",
        "flyer": (base + ev.data["flyer"]) if ev.data.get("flyer") else None,
        "flyer_alt": ev.data.get("flyer_alt"),
        "ticketing_url": ev.data.get("ticketing_url"),
        "more_url": ev.data.get("more_url"),
        "join_url": ev.join,
        "join_source": ev.data.get("join_source") if ev.join else None,
        "join_read": ev.data["_join_read"].isoformat() if ev.join and "_join_read" in ev.data else None,
        "source": ev.data["source"],
        "source_read": ev.data["_source_read"].isoformat(),
        "updated": ev.updated.isoformat(),
        "sequence": ev.sequence,
        "next": [{"start": s.strftime("%Y-%m-%dT%H:%M:%SZ"), "end": e.strftime("%Y-%m-%dT%H:%M:%SZ")} for _, s, e in occ[:nxt]],
    }
    return d


def write(path: str, content: str | bytes):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if isinstance(content, bytes) else "w"
    with open(path, mode, **({} if isinstance(content, bytes) else {"encoding": "utf-8", "newline": ""})) as fh:
        fh.write(content)


def rss(events: list[Event], feed: list[dict], cfg: dict, now: dt.datetime) -> str:
    from email.utils import format_datetime
    base = cfg["base_url"]
    esc = lambda s: html.escape(s, quote=True)
    items = []
    for d in feed:
        if not d["next"]:
            continue
        nxt = d["next"][0]["start"]
        when = dt.datetime.strptime(nxt, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone(ZoneInfo(d["timezone"]))
        whenl = when.strftime("%a %-d %b %Y") + ("" if d["all_day"] else when.strftime(", %H:%M ") + city(d["timezone"]) + " time")
        desc = f"<p>{esc(d['summary'])}</p><p>Next: {esc(whenl)}. Where: {esc(d['where'])}.</p>"
        if d["ticketing_url"]:
            desc += f'<p><a href="{esc(d["ticketing_url"])}">Register or give</a></p>'
        desc += f'<p><a href="{esc(d["ics"])}">Add to my calendar</a></p>'
        pub = dt.datetime.combine(dt.date.fromisoformat(d["updated"]), dt.time()).replace(tzinfo=UTC)
        enc = ""
        if d["flyer"]:
            fp = os.path.join(cfg["_root"], [e for e in events if e.uid == d["uid"]][0].data["flyer"])
            mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp", "gif": "image/gif",
                    "svg": "image/svg+xml", "avif": "image/avif"}[fp.rsplit(".", 1)[1].lower()]
            enc = f'<enclosure url="{esc(d["flyer"])}" length="{os.path.getsize(fp)}" type="{mime}"/>'
        cats = "".join(f"<category>{esc(t)}</category>" for t in d["tags"])
        items.append((nxt, f"<item><title>{esc(d['title'])}</title><link>{esc(d['url'])}</link>"
                           f'<guid isPermaLink="false">{esc(d["uid"])}.{esc(cfg["id_domain"])}</guid>'
                           f"<pubDate>{format_datetime(pub)}</pubDate><description>{esc(desc)}</description>{cats}{enc}</item>"))
    items.sort()
    return ('<?xml version="1.0" encoding="utf-8"?>\n<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">'
            f"<channel><title>{esc(cfg['name'])}</title><link>{esc(base)}</link><description>{esc(cfg['description'])}</description>"
            f'<language>{esc(cfg["language"])}</language><lastBuildDate>{format_datetime(now)}</lastBuildDate>'
            f'<atom:link href="{esc(base)}feeds/rss.xml" rel="self" type="application/rss+xml"/>'
            f"<generator>{GENERATOR}</generator>" + "".join(i for _, i in items) + "</channel></rss>\n")


# ─────────────────────────────────────────────────────────────────────────────────────── the private lane ──

SKIP_DIRS = {".git", "__pycache__", "node_modules"}


def text_files(root: str):
    """(path from root, text) of every text file under root, the built folder and drafts included."""
    for dirpath, dirnames, files in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for f in sorted(files):
            p = os.path.join(dirpath, f)
            if os.path.islink(p) or not os.path.isfile(p):
                continue
            with open(p, "rb") as fh:
                raw = fh.read()
            if b"\0" not in raw[:4096]:
                yield os.path.relpath(p, root), raw.decode("utf-8", errors="replace")


def private_traces(root: str, cfg: dict):
    """In a public calendar: stop when any file, a draft or a retired one included, bears a private lane's mark.
    In a private lane: stop when anything there would publish it."""
    if cfg["lane"] == "private":
        wf = os.path.join(root, ".github", "workflows")
        bad = [rel for rel, text in (text_files(wf) if os.path.isdir(wf) else [])
               if re.search(r"deploy-pages|upload-pages-artifact|gh-pages|pages:\s*write", text)]
        if bad:
            raise SystemExit(f"A private lane is never published: take {', '.join(bad)} out of .github/workflows/")
        return
    template = cfg["base_url"].endswith("/calendar-template/")  # the template alone holds the lane's empty skeleton
    found = [rel for rel, text in text_files(root)
             if rel.endswith((".md", ".toml", ".ics", ".json", ".txt", ".yml", ".yaml", ".csv", ".html", ".xml"))
             and not (template and rel.split(os.sep)[0] == "private-lane")
             and (PRIVATE_MARKS.search(text) or (rel.endswith(".ics") and re.search(r"(?m)^(?:UID:private-|CLASS:PRIVATE)", text)))]
    if found:
        raise SystemExit("The calendar was not built. T" + PRIVATE_HERE[1:] + ":\n  " + "\n  ".join(found))


def build_private(root: str, out: str, cfg: dict, events: list[Event], today: dt.date | None, quiet: bool) -> dict:
    """The .ics files and a plain list, for the events' own people. No page, no RSS, no JSON feed."""
    now = dt.datetime.combine(today or dt.date.today(), dt.time(12)).replace(tzinfo=UTC)
    feed = [feed_event(e, cfg, now, now + dt.timedelta(days=cfg["window"]["future_days"])) for e in events]
    write(os.path.join(out, "calendar.ics"), vcalendar(events, cfg).encode("utf-8"))
    for e in events:
        write(os.path.join(out, "ics", f"{e.uid}.ics"), vcalendar([e], cfg, name=e.title).encode("utf-8"))
    cell = lambda s: str(s).replace("|", "\\|").replace("\n", " ")
    rows = []
    for e in sorted(events, key=lambda e: (e.start.isoformat(), e.uid)):
        when = e.start.isoformat() if e.all_day else f"{e.start:%A} {e.start:%H:%M} to {e.end:%H:%M}, {e.tzid}"
        rule = rrule_text(e.rule, e.tz, e.all_day) if e.rule else f"once, {e.start:%Y-%m-%d}"
        way = "in the file" if e.join else f"[the community's own page]({event_url(e, cfg)})"
        rows.append(f"| {cell(e.title)} | {when} | `{rule}` | {cell(e.data['who'])} | {way} | [`{e.uid}.ics`](ics/{e.uid}.ics) |")
    write(os.path.join(out, "README.md"),
          f"# {cfg['name']}: the list\n\n*Written by `python3 -I tools/calgen.py build`; do not edit. Private: please do not pass it on.*\n\n"
          "All of them in one file: [`calendar.ics`](calendar.ics). How to add it to a calendar app: `PRIVATE-LANE.md`.\n\n"
          "| Event | When | Repeats | For | The way in | One event |\n| --- | --- | --- | --- | --- | --- |\n" + "\n".join(rows) + "\n")
    if not quiet:
        print(f"built {len(events)} private events into {os.path.relpath(out, root)}/ (no page, no feed)")
    return {"cfg": cfg, "events": events, "doc": {"events": feed}, "occ": []}


def _plain(s: str) -> str:
    return re.sub(r"\W+", " ", s, flags=re.UNICODE).casefold().strip()


def guard(root: str, public: str) -> int:
    """Compare a private lane with the public calendar beside it. Names the private file and the public one; never
    prints what was found, so its output is safe to paste."""
    cfg = load_config(root)
    if cfg["lane"] != "private":
        raise SystemExit("guard runs in a private lane (calendar.toml, [privacy] lane = \"private\")")
    pcfg = load_config(public)
    if pcfg["lane"] != "public":
        raise SystemExit("guard: --public must be the public calendar")
    events = load_events(root, cfg)
    private_traces(public, pcfg)
    shown = {e.uid: e for e in load_events(public, pcfg)}
    files = list(text_files(public))
    probs, needles = [], []
    for e in events:
        pub = shown.get(e.data.get("public_uid", ""))
        if e.data.get("public_uid") and not pub:
            probs.append(f"{e.rel}: public_uid names no event on the public calendar")
        if pub and pub.join:
            probs.append(f"{e.rel}: the public calendar shows a join link for this event ({pub.rel})")
        needles.append((e.rel, "its uid", e.uid))
        link = e.data.get("member_join_url")
        if link:
            u = urllib.parse.urlsplit(link)
            needles.append((e.rel, "its link", u.path.rsplit("/", 1)[-1]))
            for v in urllib.parse.parse_qs(u.query).get("pwd", []):
                needles.append((e.rel, "its link's passcode", v))
        texts = [ln.strip() for ln in e.body.splitlines() if len(_plain(ln)) >= 25]
        if not pub:
            texts += [e.summary.strip()] + ([e.data["who"]] if len(_plain(e.data["who"])) >= 25 else [])
            for o in shown.values():
                if _plain(o.title) == _plain(e.title):
                    probs.append(f"{e.rel}: an event of the same title is on the public calendar ({o.rel}). If the "
                                 "community publishes it, say so with public_uid; if not, it must come off")
            needles += [(e.rel, "its title", f"title: {q}{e.title}{q}") for q in ('"', "'", "")]
        needles += [(e.rel, "its text", t) for t in texts]
    flat = [(rel, text, " " + _plain(text) + " ") for rel, text in files]
    for src, what, s in needles:
        for rel, text, plain in flat:
            if s in text or (what == "its text" and f" {_plain(s)} " in plain):
                probs.append(f"{src}: {what} is in the public calendar's {rel}")
    inside = subprocess.run(["git", "-C", public, "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True)
    history = inside.returncode == 0
    if history:
        for src, what, s in needles:
            r = subprocess.run(["git", "-C", public, "log", "--all", "--format=%h", "-S" + s], capture_output=True, text=True)
            if r.returncode != 0:
                probs.append("the public calendar's history could not be read")
                break
            if r.stdout.strip():
                probs.append(f"{src}: {what} is in the public calendar's history (commit {r.stdout.split()[0]})")
    if probs:
        print("guard: FAILED")
        for p in dict.fromkeys(probs):
            print("  " + p)
        return 1
    print(f"guard: {len(events)} private events; nothing private to them in the public calendar's {len(files)} text files"
          + (" or its history" if history else " (not a git repository: no history read)"))
    return 0


def build(root: str, out: str, today: dt.date | None = None, quiet: bool = False) -> dict:
    cfg = load_config(root)
    cfg["_root"] = root
    private_traces(root, cfg)
    events = load_events(root, cfg)
    if cfg["lane"] == "private":
        return build_private(root, out, cfg, events, today, quiet)
    now = dt.datetime.now(UTC).replace(microsecond=0)
    if today:
        now = dt.datetime.combine(today, dt.time(12)).replace(tzinfo=UTC)
    frm = now - dt.timedelta(days=cfg["window"]["past_days"])
    to = now + dt.timedelta(days=cfg["window"]["future_days"])
    os.makedirs(out, exist_ok=True)
    feed = [feed_event(e, cfg, now, to) for e in events]
    doc = {
        "version": FEED_VERSION,
        "generated": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generator": GENERATOR,
        "calendar": {"name": cfg["name"], "home": cfg["home"], "url": cfg["base_url"], "timezone": cfg["default_timezone"],
                     "ics": cfg["base_url"] + "calendar.ics", "rss": cfg["base_url"] + "feeds/rss.xml",
                     "json": cfg["base_url"] + "feeds/events.json", "description": cfg["description"]},
        "events": sorted(feed, key=lambda d: (d["next"][0]["start"] if d["next"] else "9999", d["uid"])),
    }
    write(os.path.join(out, "feeds", "events.json"), json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    write(os.path.join(out, "feeds", "rss.xml"), rss(events, doc["events"], cfg, now))
    write(os.path.join(out, "calendar.ics"), vcalendar(events, cfg).encode("utf-8"))
    for e in events:
        write(os.path.join(out, "ics", f"{e.uid}.ics"), vcalendar([e], cfg, name=e.title).encode("utf-8"))
    write(os.path.join(out, ".nojekyll"), "")
    # Occurrences for the human pages, within the window.
    occ = []
    for e in events:
        for ls, s, en in e.occurrences(frm, to):
            o = {"u": e.uid, "s": int(s.timestamp() * 1000), "e": int(en.timestamp() * 1000), "l": fmt_local_label(ls, e)}
            if e.all_day:
                o["d"] = ls.isoformat()
            occ.append(o)
    occ.sort(key=lambda o: (o["s"], o["u"]))
    sys.path.insert(0, HERE)
    import page  # noqa: E402  (tools/page.py: the human pages)
    page.write_site(root, out, cfg, events, doc, occ, now)
    if not quiet:
        print(f"built {len(events)} events, {len(occ)} occurrences in the window, into {os.path.relpath(out, root)}/")
    return {"cfg": cfg, "events": events, "doc": doc, "occ": occ}


def without_public_joins(text: str, events: list[Event]) -> str:
    """The built text with each checked join_url taken out, whole, in the ways a page writes it. Any other link, and
    any passcode outside its link, is still there for the privacy rules to find."""
    for link in sorted({e.join for e in events if e.join}, key=len, reverse=True):
        for form in {link, html.escape(link), urllib.parse.quote_plus(link)}:
            text = re.sub(re.escape(form) + r"(?![A-Za-z0-9_-])", " ", text)
    return text


def check(root: str, out: str, today: dt.date | None = None) -> int:
    res = build(root, out, today, quiet=True)
    cfg, events, doc = res["cfg"], res["events"], res["doc"]
    probs = []
    files = [os.path.join(out, "calendar.ics")] + [os.path.join(out, "ics", f"{e.uid}.ics") for e in events]
    for f in files:
        with open(f, "rb") as fh:
            probs += validate_ics_bytes(fh.read(), os.path.relpath(f, out))
    with open(os.path.join(out, "calendar.ics"), encoding="utf-8", newline="") as fh:
        cal = read_ics(fh.read())[0]
    by_uid = {d["uid"]: d for d in doc["events"]}
    seen = 0
    for c in cal["children"]:
        if c["name"] != "VEVENT":
            continue
        seen += 1
        uid = prop(c, "UID")[1].removesuffix("." + cfg["id_domain"])
        d = by_uid.get(uid)
        if not d:
            probs.append(f"calendar.ics: {uid} is not in feeds/events.json")
            continue
        sp, sv = prop(c, "DTSTART")
        ep, evv = prop(c, "DTEND")
        want_s = d["start"].replace("-", "").replace(":", "")
        if d["all_day"]:
            want_e = (dt.date.fromisoformat(d["end"]) + dt.timedelta(days=1)).strftime("%Y%m%d")
        else:
            want_e = d["end"].replace("-", "").replace(":", "")
        checks = [
            ("SUMMARY", ics_unescape(prop(c, "SUMMARY")[1]), d["title"]),
            ("DTSTART", sv, want_s), ("DTEND", evv, want_e),
            ("TZID", sp.get("TZID"), None if d["all_day"] else d["timezone"]),
            ("RRULE", (prop(c, "RRULE") or ({}, None))[1], d["repeat"]),
            ("STATUS", prop(c, "STATUS")[1].lower(), d["status"]),
            ("URL", prop(c, "URL")[1], d["join_url"] or d["url"]),
            ("CONFERENCE", (prop(c, "CONFERENCE") or ({}, None))[1], d["join_url"]),
            ("CATEGORIES", ",".join(ics_unescape(x) for x in re.split(r"(?<!\\),", (prop(c, "CATEGORIES") or ({}, ""))[1]) if x),
             ",".join(d["tags"])),
        ]
        exd = prop(c, "EXDATE")
        checks.append(("EXDATE", exd[1].split(",") if exd else [], [x.replace("-", "").replace(":", "") for x in d["except"]]))
        for name, got, want in checks:
            if got != want:
                probs.append(f"calendar.ics: {uid}: {name} is {got!r} but the JSON says {want!r}")
    if seen != len(doc["events"]):
        probs.append(f"calendar.ics holds {seen} events, feeds/events.json {len(doc['events'])}")
    # The privacy rules again, over everything built.
    for dirpath, _, fs in os.walk(out):
        for f in fs:
            if not re.search(r"\.(html|ics|json|xml|js|css|txt)$", f):
                continue
            p = os.path.join(dirpath, f)
            with open(p, encoding="utf-8") as fh:
                text = fh.read()
            # An event's own page and file may hold only its own link; the whole calendar's, every checked one.
            own = [e for e in events if os.path.relpath(p, out) in (os.path.join("e", e.uid, "index.html"), os.path.join("ics", e.uid + ".ics"))]
            if f.endswith(".ics"):
                text = re.sub(r"\r?\n[ \t]", "", text)
            text = without_public_joins(text, own or events)
            text = re.sub(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?Z?)?|\d{8}(T\d{6}Z?)?|\b\d{12,13}\b", " ", text)
            for pat, what in cfg["_forbid"]:
                for m in pat.finditer(text):
                    probs.append(f"{os.path.relpath(p, out)}: {what} found: {m.group(0)[:4]}…")
    if probs:
        print("check: FAILED")
        for p in probs:
            print("  " + p)
        return 1
    joins = sum(1 for e in events if e.join)
    if cfg["lane"] == "private":
        print(f"check: a private lane: {len(events)} events; {len(files)} .ics files valid; {joins} with a members' link; no "
              f"passcode outside a link, address or phone number in {out}. Next: guard, against the public calendar")
        return 0
    print(f"check: {len(events)} events; {len(files)} .ics files valid; every event in calendar.ics matches "
          f"feeds/events.json ({seen} of {len(doc['events'])}); no "
          + (f"join link but the {joins} public meetings' own, each with its source, and no " if joins else "join link, ")
          + f"passcode, address or phone number in {out}")
    return 0


def payload(old_path: str, new_path: str) -> int:
    def load(p):
        try:
            with open(p, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {"events": []}
    old, new = load(old_path), load(new_path)
    sig = lambda d: hashlib.sha256(json.dumps({k: d.get(k) for k in (
        "title", "summary", "start", "end", "timezone", "repeat", "except", "where", "status", "ticketing_url",
        "more_url", "flyer", "tags", "sequence", "body_markdown") + (("join_url",) if d.get("join_url") else ())}, sort_keys=True).encode()).hexdigest()
    o = {d["uid"]: sig(d) for d in old.get("events", [])}
    n = {d["uid"]: d for d in new.get("events", [])}
    added = sorted(u for u in n if u not in o)
    removed = sorted(u for u in o if u not in n)
    changed = sorted(u for u in n if u in o and o[u] != sig(n[u]))
    if not (added or removed or changed):
        print("no change in the set of events", file=sys.stderr)
        return 3
    cal = new.get("calendar", {})
    body = {
        "type": "calendar.events.changed",
        "version": FEED_VERSION,
        "calendar": {k: cal.get(k) for k in ("name", "home", "url", "ics", "json", "rss")},
        "added": [_brief(n[u]) for u in added],
        "changed": [_brief(n[u]) for u in changed],
        "removed": removed,
        "generated": new.get("generated"),
    }
    print(json.dumps(body, ensure_ascii=False, indent=2))
    return 0


def _brief(d: dict) -> dict:
    return {k: d.get(k) for k in ("uid", "title", "summary", "url", "ics", "flyer", "ticketing_url", "more_url", "tags")} | {
        "next": d["next"][0]["start"] if d.get("next") else None, "timezone": d.get("timezone")}


def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="calgen", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("build", "check"):
        p = sub.add_parser(name)
        p.add_argument("--root", default=os.getcwd())
        p.add_argument("--out", help="default: dist, or for-members in a private lane")
        p.add_argument("--today", type=dt.date.fromisoformat)
    p = sub.add_parser("expand")
    p.add_argument("uid")
    p.add_argument("--root", default=os.getcwd())
    p.add_argument("--weeks", type=int, default=4)
    p.add_argument("--today", type=dt.date.fromisoformat)
    p = sub.add_parser("payload")
    p.add_argument("old")
    p.add_argument("new")
    p = sub.add_parser("guard")
    p.add_argument("--root", default=os.getcwd())
    p.add_argument("--public", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "payload":
        return payload(a.old, a.new)
    root = os.path.abspath(a.root)
    if a.cmd == "guard":
        return guard(root, os.path.abspath(a.public))
    if a.cmd in ("build", "check") and not a.out:
        a.out = "for-members" if load_config(root)["lane"] == "private" else "dist"
    if a.cmd == "build":
        build(root, os.path.join(root, a.out), a.today)
        return 0
    if a.cmd == "check":
        return check(root, os.path.join(root, a.out), a.today)
    cfg = load_config(root)
    ev = {e.uid: e for e in load_events(root, cfg)}.get(a.uid)
    if not ev:
        print(f"no event with uid {a.uid}")
        return 1
    t0 = dt.datetime.combine(a.today or dt.date.today(), dt.time()).replace(tzinfo=UTC)
    for ls, s, e in ev.occurrences(t0, t0 + dt.timedelta(weeks=a.weeks)):
        print(f"{fmt_local_label(ls, ev)} {ev.tzid:<22} = {s:%Y-%m-%d %H:%M}Z to {e:%H:%M}Z")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
