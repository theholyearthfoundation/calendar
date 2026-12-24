#!/usr/bin/env python3
"""Read a community's public calendar again, and show what changed as a diff of event files.

  python3 -I scripts/sync.py              show the diff (changes nothing)
  python3 -I scripts/sync.py --write      write the new and changed files; move ended ones to events/retired/
  python3 -I scripts/sync.py --only NAME  one source from sync.toml or sync.local.toml
  python3 -I scripts/sync.py --local FILE read the local sources from FILE instead of ./sync.local.toml

This is the "first layer": people keep editing where they edit today (a public Google Calendar, say), and this
calendar follows when someone runs this and commits the result. It never runs by itself.

Each source in sync.toml names a PUBLIC PAGE and the calendar's own name. The script finds the calendar's public
iCal address on that page each time it runs, so no feed address is written into this repository (a Google feed's
address can be an email address). It prints calendar names, never addresses.

What it copies: the title, the times and repeat rule, "online" or the city, the kind of gathering, and description
lines that carry no join detail. What it never copies: a meeting link, a passcode or meeting id, a phone number, an
email address or handle, a street address (unless the source says `where = "venue"`), and, for style "recovery",
anything that may name a person. Events it holds back are counted by reason, never listed by title.

A LOCAL source (sync.local.toml, which .gitignore keeps out of the repository) gives `feed = "<address>"` in place
of `page` and `calendar`: a calendar its keeper published by link but not on a public page. Its address is read
from that file only and is never printed or written anywhere. A local source must also give
  only  = [patterns]   an event comes across only if its title matches one of these (an allowlist), and
  never = [patterns]   anything matching one of these is held back, even if `only` matched;
and the script refuses to run one without both. Its events cite `source_text` (for example "O-R-G's own published
calendar"), with no address, and copy no description unless the source says `description = true`.

Every source, local or not, holds back a title that reads as a meeting between named people: "between X and Y", a
consultation, an introduction, a 1:1, and (style "plain") "with" followed by a capitalised name.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import difflib
import hashlib
import html
import os
import re
import sys
import tomllib
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import calgen  # noqa: E402

UTC = dt.timezone.utc
UA = "calendar-sync/1.0 (a home's own calendar; reads public pages only)"


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", errors="replace")


def find_google_calendars(page_html: str) -> list[str]:
    """Every public calendar a page links or embeds (Google embeds and iCal links, Apple public calendars, .ics
    files), as addresses kept in memory only."""
    ids = set()
    for m in re.finditer(r"calendar\.google\.com/calendar/ical/([^/\"'\s<>]+)/public/basic\.ics", page_html):
        ids.add(urllib.parse.unquote(m.group(1)))
    for m in re.finditer(r"calendar\.google\.com/calendar/(?:embed|u/\d+/embed)\?([^\"'<>\s]+)", page_html):
        q = urllib.parse.parse_qs(html.unescape(m.group(1)))
        for s in q.get("src", []):
            s = s.strip()
            if "@" in s or "%40" in s:
                ids.add(urllib.parse.unquote(s))
            else:
                try:
                    dec = base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)).decode("utf-8")
                    if "@" in dec:
                        ids.add(dec)
                except Exception:
                    pass
    found = ["https://calendar.google.com/calendar/ical/" + urllib.parse.quote(i, safe="") + "/public/basic.ics" for i in sorted(ids)]
    # Any other published calendar the page links: an Apple "Public Calendar" (webcal://…), or a plain .ics file.
    for m in re.finditer(r"""(?:href|src)=["']((?:webcal|https)://[^"'<>\s]+?(?:\.ics|/published/[^"'<>\s]+))["']""", page_html):
        u = html.unescape(m.group(1))
        if "calendar.google.com" in u:
            continue
        u = "https://" + u.split("://", 1)[1]
        if u not in found:
            found.append(u)
    return found


def slugify(s: str) -> str:
    s = re.sub(r"[^\w\s-]", " ", s.lower())
    s = s.encode("ascii", "ignore").decode()
    s = re.sub(r"[\s_-]+", "-", s).strip("-")
    return s[:60].strip("-") or "event"


def parse_dt(params: dict, value: str, fallback_tz: str):
    """(local naive datetime or date, tzid or None)."""
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        return dt.datetime.strptime(value[:8], "%Y%m%d").date(), None
    if value.endswith("Z"):
        u = dt.datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        tz = params.get("TZID") or fallback_tz
        return u.astimezone(ZoneInfo(tz)).replace(tzinfo=None), tz
    tz = params.get("TZID") or fallback_tz
    return dt.datetime.strptime(value, "%Y%m%dT%H%M%S"), tz


def text_of(raw: str) -> list[str]:
    t = calgen.ics_unescape(raw)
    t = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = html.unescape(t).replace("\xa0", " ")
    return [re.sub(r"\s+", " ", x).strip() for x in t.split("\n")]


JOIN = re.compile(r"(?i)zoom\.|join zoom|zoom (?:link|id|meeting id)|meet\.google|passcode|password|pass code|meeting id|code secret|id de r[ée]union|one tap|"
                  r"dial|tap mobile|join (us )?(on|via|with)|\bsip\b|join instructions|hosted on|anim[ée]e|inviting you|"
                  r"placeholder|google'?s ui|questions:|sign up|https?://|www\.|\.com\b|\.org\b|t\.me|signal|whatsapp|"
                  r"telegram|discord|calendar invite|register|rsvp")
PERSONISH = re.compile(r"(?:\b(?:with|by|host(?:ed)?|led|chair(?:ed)?|facilitat\w*|secretary|contact|ask for|speaker:?)\s+"
                       r"[A-Z][a-z]+)|\(([A-Z][a-z]+)(\s*(?:&|,|and)\s*[A-Z][a-z]+)+\)")
TITLE_PERSON = re.compile(r"\(([A-Z][a-z]+)(\s*(?:&|,|and)\s*[A-Z][a-z]+)+\)|\b(?:with|by|hosted by|led by)\s+[A-Z][a-z]+\s+[A-Z][a-z]+\b")
STREET = re.compile(r"\b\d{1,5}\s+(?:[NSEW]\.?\s+)?(?:[A-Z][A-Za-z.'-]*\s+){1,4}(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|Way|Court|Ct|Place|Pl|Trail|Parkway|Pkwy|Highway|Hwy)\b\.?")
MEETING = re.compile(r"(?i)\bbetween\b.+\band\b|\bconsult(?:ation|ations|ing)?\b|\bintroduct(?:ion|ions|ory)\b|\bintro\b|"
                     r"\b1\s*:\s*1\b|\b1[- ]on[- ]1\b|\bone[- ](?:on|to)[- ]one\b")
WITH_NAME = re.compile(r"\bwith\s+[A-Z][a-z]+")
HELD_MEETING = "reads as a meeting between named people"
HELD_PERSON = "its title may name a person"
HELD_NEVER = "matches this source's never list"
HELD_ONLY = "not on this source's only list"
FORBID = [p for p, _ in calgen.DEFAULT_FORBID]
DROP: list[str] = []  # a source's own `drop` patterns: lines or paragraphs that never come across


def safe_lines(lines: list[str], title: str, style: str) -> list[str]:
    out = []
    tnorm = re.sub(r"\W+", "", title.lower())
    for ln in lines:
        ln = re.sub(r"\s@\s", " at ", ln)
        if not ln or set(ln) <= set("-–—*_~ ") or re.sub(r"\W+", "", ln.lower()) in (tnorm, ""):
            continue
        if JOIN.search(ln) or "@" in ln or re.search(r"\d{5,}", ln) or re.search(r"\+\d", ln) or ln.endswith(":"):
            continue
        if any(re.search(p, ln) for p in DROP) or STREET.search(ln):
            continue
        if difflib.SequenceMatcher(None, re.sub(r"\W+", " ", ln.lower()), re.sub(r"\W+", " ", title.lower())).ratio() > 0.75:
            continue
        ln = re.sub(r"\*{3,}", "**", ln)
        if any(re.search(p, ln) for p in FORBID):
            continue
        if style == "recovery" and PERSONISH.search(ln):
            continue
        out.append(ln)
    return out


def normalize_rrule(rr: str) -> str:
    """Apple writes "the first Sunday of each month" as BYDAY=SU;BYSETPOS=1, and sometimes a weekly rule with a
    numbered weekday. Say both the way this calendar reads them: BYDAY=1SU, and a plain weekday for a weekly rule."""
    parts = dict(p.split("=", 1) for p in rr.strip().removeprefix("RRULE:").split(";") if "=" in p)
    if (parts.get("FREQ") == "MONTHLY" and re.fullmatch(r"MO|TU|WE|TH|FR|SA|SU", parts.get("BYDAY", ""))
            and re.fullmatch(r"-?[1-5]", parts.get("BYSETPOS", ""))):
        parts["BYDAY"] = parts.pop("BYSETPOS") + parts["BYDAY"]
    if parts.get("FREQ") == "WEEKLY" and "BYDAY" in parts:
        parts["BYDAY"] = ",".join(re.sub(r"^[+-]?\d+", "", d) for d in parts["BYDAY"].split(","))
    return ";".join(f"{k}={v}" for k, v in parts.items())


def city_from(location: str, title: str, src: dict) -> str:
    """"online", or the city as the source names it; never a street address unless the source asks for the venue."""
    mode = src.get("where", "online")
    if mode == "online":
        return "online"
    loc = calgen.ics_unescape(location or "").replace("\n", ", ").strip()
    if mode == "city" and "://" in loc:
        return "online"  # a link in the place of a place: the gathering is online
    if mode == "city" and not loc and src.get("where_empty"):
        return src["where_empty"]
    if mode == "venue" and loc:
        return loc[:180]
    m = re.search(src.get("title_city", r"$^"), title)
    if m:
        c = m.group(1).strip()
    else:
        us = re.search(r",\s*([A-Za-z .'’-]+?),?\s+([A-Z]{2})(?:\s+\d{5}(?:-\d{4})?)?\s*(?:,\s*(?:USA|United States))?\s*$", loc)
        c = f"{us.group(1).strip()}, {us.group(2)}" if us else src.get("where_default", "In person")
    if mode == "hybrid":
        return f"{c}, and online"
    return c


def kind_lines(lines: list[str]):
    """Entheo's events open with '~ Title ~', the kind ('Ceremony event by video with …'), a tagline and 'For …'."""
    info = {"kind": "", "with": "", "tagline": "", "audience": "", "body": [], "donation": "", "register": "", "where_city": ""}
    if not lines or not lines[0].startswith("~"):
        return None
    head = [x for x in lines[1:8] if x]
    if head:
        k = head[0]
        mw = re.match(r"^(.*?)(?:\s+with\s+(.*))?$", k)
        info["kind"] = mw.group(1).strip()
        info["with"] = (mw.group(2) or "").strip()
        mc = re.search(r"\bin\s+([A-Z][A-Za-z .'-]+,\s*[A-Z]{2})\b", info["kind"])
        if mc:
            info["where_city"] = mc.group(1)
    if len(head) > 1:
        info["tagline"] = head[1]
    for x in head[2:4]:
        if x.lower().startswith("for "):
            info["audience"] = x
    seps = [i for i, x in enumerate(lines) if re.fullmatch(r"-{3,}", x)]
    if seps:
        stop = seps[1] if len(seps) > 1 else len(lines)
        info["body"] = lines[seps[0] + 1:stop]
    for i, x in enumerate(lines):
        if x.lower().startswith("requested donation"):
            info["donation"] = x
        if "may register at" in x.lower() and i + 1 < len(lines):
            m = re.search(r"https://www\.zeffy\.com/[^\s]+", lines[i + 1])
            if m:
                info["register"] = m.group(0)
    return info


def paragraphs(lines: list[str]) -> list[str]:
    paras, cur = [], []
    for x in lines:
        if not x:
            if cur:
                paras.append(" ".join(cur))
                cur = []
        else:
            cur.append(x)
    if cur:
        paras.append(" ".join(cur))
    return paras


def fm_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(fm_value(x) for x in v) + "]"
    s = str(v)
    if s == "" or re.search(r"[:#\[\]{},&*!|>'\"%@`]|^\s|\s$|^(true|false|-?\d+)$", s):
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return s


ORDER = ["uid", "title", "start", "end", "timezone", "where", "repeat", "except", "summary", "flyer", "flyer_alt",
         "ticketing_url", "more_url", "join_url", "join_source", "join_read", "open_to_public", "tags", "status", "source", "source_read", "source_note", "updated", "sequence",
         "sync", "sync_key", "keep"]


def render_file(fm: dict, body: str) -> str:
    lines = ["---"]
    for k in ORDER:
        if k in fm and fm[k] not in (None, "", []):
            lines.append(f"{k}: {fm_value(fm[k])}")
    lines.append("---")
    return "\n".join(lines) + "\n" + (body.strip() + "\n" if body.strip() else "")


def last_occurrence_after(start, rule: dict, tz: ZoneInfo, today: dt.date) -> bool:
    """Does this series have an occurrence on or after today?"""
    for ls in calgen.local_starts(start, rule, today + dt.timedelta(days=400), tz):
        d = ls if not isinstance(ls, dt.datetime) else ls.date()
        if d >= today:
            return True
    return False


def events_from(src: dict, cal: dict, cfg: dict, today: dt.date, read_day: dt.date):
    fallback = prop_val(cal, "X-WR-TIMEZONE") or cfg["default_timezone"]
    out, held = [], []
    vevents = [c for c in cal["children"] if c["name"] == "VEVENT"]
    overrides = {}
    for c in vevents:
        rid = calgen.prop(c, "RECURRENCE-ID")
        if rid:
            overrides.setdefault(prop_val(c, "UID"), []).append(c)
    style = src.get("style", "plain")
    DROP[:] = src.get("drop", [])
    for c in vevents:
        if calgen.prop(c, "RECURRENCE-ID"):
            continue
        uid_src = prop_val(c, "UID")
        title = calgen.ics_unescape(prop_val(c, "SUMMARY") or "").strip()
        title = re.sub(r"\s{2,}", " ", title)
        if prop_val(c, "STATUS") == "CANCELLED" or prop_val(c, "CLASS") in ("PRIVATE", "CONFIDENTIAL") or title in ("", "Busy"):
            continue
        sp = calgen.prop(c, "DTSTART")
        if not sp:
            continue
        start, tz = parse_dt(sp[0], sp[1], fallback)
        ep = calgen.prop(c, "DTEND")
        if ep:
            end, _ = parse_dt(ep[0], ep[1], tz or fallback)
            if tz and isinstance(end, dt.datetime) and ep[1].endswith("Z") is False and ep[0].get("TZID") and ep[0]["TZID"] != tz:
                end = end.replace(tzinfo=ZoneInfo(ep[0]["TZID"])).astimezone(ZoneInfo(tz)).replace(tzinfo=None)
        else:
            end = start + (dt.timedelta(days=1) if not isinstance(start, dt.datetime) else dt.timedelta(hours=1))
        all_day = not isinstance(start, dt.datetime)
        if all_day:
            end = end - dt.timedelta(days=1)  # iCal's end is the day after; ours is the last day
            tz = fallback
        zone = ZoneInfo(tz)
        rr = prop_val(c, "RRULE")
        rule = None
        if rr:
            try:
                rule = calgen.parse_rrule(normalize_rrule(rr), title)
            except calgen.EventError as e:
                held.append((title, "its repeat rule is not one this calendar reads"))
                continue
            if not last_occurrence_after(start, rule, zone, today):
                continue
        else:
            fin = end if not isinstance(end, dt.datetime) else end.date()
            if fin < today:
                continue
        if MEETING.search(title) or (style == "plain" and WITH_NAME.search(title)):
            held.append((title, HELD_MEETING))
            continue
        if style == "recovery" and TITLE_PERSON.search(title):
            held.append((title, HELD_PERSON))
            continue
        if src.get("local_only"):
            if any(re.search(p, title) for p in src["never"]):
                held.append((title, HELD_NEVER))
                continue
            if not any(re.search(p, title) for p in src["only"]):
                held.append((title, HELD_ONLY))
                continue
        lines = []
        dprop = calgen.prop(c, "DESCRIPTION")
        if dprop and src.get("description", not src.get("local_only")):
            lines = text_of(dprop[1])
        info = kind_lines(lines) if style == "entheo" else None
        loc = prop_val(c, "LOCATION") or ""
        if info and info["where_city"]:
            where = info["where_city"]
        elif info and "by video" in info["kind"]:
            where = "online"
        else:
            where = city_from(loc, title, src)
        tags = list(src.get("tags", []))
        if src.get("auto_tags", True) and where != src.get("where_empty"):
            tags.append("online" if where == "online" else ("hybrid" if where.endswith("and online") else "in-person"))
        body_parts = []
        if info:
            summary = info["tagline"] or src.get("summary", "")
            if info["kind"]:
                tags.append(slugify(re.sub(r"\s+event.*$", "", info["kind"]))[:30])
                body_parts.append(f"*{info['kind'].rstrip('.')}.*")
            if info["audience"]:
                body_parts.append(info["audience"].rstrip(".") + ".")
            if info["with"] and src.get("presenters", True) and "home" not in loc.lower():
                body_parts.append(f"With {info['with']}, as Entheo Community's events page lists it.")
            filtered = []
            for x in info["body"]:
                ok = safe_lines([x], title, style) if x else []
                filtered.append(ok[0] if ok else "")
            paras = [p for p in paragraphs(filtered) if p]
            body_parts += paras[: src.get("paragraphs", 2)]
            if info["donation"] and not JOIN.search(info["donation"]):
                body_parts.append(info["donation"])
        else:
            kept = safe_lines(lines, title, style)
            summary = kept[0] if kept else ""
            if len(summary) > 280:
                summary = summary[:277].rsplit(" ", 1)[0] + "…"
            body_parts = kept[1:5]
            if not summary:
                summary = src.get("summary", "")
        summary = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", summary or src.get("summary", f"{title}.")).strip()
        excepts = []
        for n, p, v in c["props"]:
            if n != "EXDATE":
                continue
            for one in v.split(","):
                x, xtz = parse_dt(p, one, tz)
                if isinstance(x, dt.datetime) and xtz and xtz != tz:
                    x = x.replace(tzinfo=ZoneInfo(xtz)).astimezone(zone).replace(tzinfo=None)
                if (x if not isinstance(x, dt.datetime) else x.date()) >= today - dt.timedelta(days=7):
                    excepts.append(x)
        moved = []
        for o in overrides.get(uid_src, []):
            rp = calgen.prop(o, "RECURRENCE-ID")
            orig, otz = parse_dt(rp[0], rp[1], tz)
            if isinstance(orig, dt.datetime) and otz and otz != tz:
                orig = orig.replace(tzinfo=ZoneInfo(otz)).astimezone(zone).replace(tzinfo=None)
            if (orig if not isinstance(orig, dt.datetime) else orig.date()) < today - dt.timedelta(days=7):
                continue
            excepts.append(orig)
            if prop_val(o, "STATUS") != "CANCELLED":
                osp = calgen.prop(o, "DTSTART")
                os_, ostz = parse_dt(osp[0], osp[1], tz)
                oep = calgen.prop(o, "DTEND")
                oe, _ = parse_dt(oep[0], oep[1], ostz) if oep else (os_ + (end - start), None)
                if (os_ if not isinstance(os_, dt.datetime) else os_.date()) >= today:
                    moved.append((os_, oe, ostz or tz))
        key = "k" + hashlib.sha256(uid_src.encode()).hexdigest()[:8]
        fm = {
            "uid": f"{src['uid_prefix']}-{slugify(title)[:48].strip('-')}-{key[1:7]}",
            "title": title,
            "start": start.isoformat() if all_day else start.strftime("%Y-%m-%dT%H:%M"),
            "end": end.isoformat() if all_day else end.strftime("%Y-%m-%dT%H:%M"),
            "timezone": tz,
            "where": where,
            "repeat": calgen.rrule_text(rule, zone, all_day) if rule else None,
            "except": sorted(x.isoformat() if all_day else x.strftime("%Y-%m-%dT%H:%M") for x in set(excepts)) if rule else None,
            "summary": summary,
            "ticketing_url": info["register"] if info and info["register"] and src.get("ticketing", True) else None,
            "more_url": src.get("more_url"),
            "tags": sorted(set(t for t in tags if t)),
            "source": src["page"] if src.get("page") else src.get("source_text"),
            "source_read": read_day.isoformat(),
            "source_note": f"{src['calendar']}, the public Google Calendar on that page" if src.get("page") else None,
            "sync": src["name"],
            "sync_key": key,
        }
        if prop_val(c, "STATUS") == "TENTATIVE":
            fm["status"] = "tentative"
        body = "\n\n".join(body_parts)
        out.append((fm, body))
        for os_, oe, otz in moved:
            fm2 = dict(fm)
            fm2.update({"uid": fm["uid"] + "-" + os_.strftime("%m%d"), "start": os_.strftime("%Y-%m-%dT%H:%M"),
                        "end": oe.strftime("%Y-%m-%dT%H:%M"), "timezone": otz, "repeat": None, "except": None,
                        "sync_key": key + "-" + os_.strftime("%Y%m%d"),
                        "summary": summary + " (This week's meeting moved to this time.)"})
            out.append((fm2, body))
    return out, held


def prop_val(comp, name):
    p = calgen.prop(comp, name)
    return p[1] if p else None


def existing_files(root: str) -> dict:
    """Every event file the sync keeps: {(sync, sync_key): (relpath, frontmatter, body)}."""
    found = {}
    evdir = os.path.join(root, "events")
    for dirpath, dirnames, files in os.walk(evdir):
        dirnames[:] = [d for d in dirnames if d not in ("retired",)]
        for f in files:
            if not f.endswith(".md") or f == "README.md":
                continue
            p = os.path.join(dirpath, f)
            with open(p, encoding="utf-8") as fh:
                txt = fh.read()
            try:
                fm, body = calgen.parse_front_matter(txt, p)
            except calgen.EventError:
                continue
            if fm.get("sync") and fm.get("sync_key"):
                found[(fm["sync"], str(fm["sync_key"]))] = (os.path.relpath(p, root), fm, body, txt)
    return found


def main(argv) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--only")
    ap.add_argument("--today", type=dt.date.fromisoformat)
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--local", help="the local sources file (default: sync.local.toml beside sync.toml)")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    cfg = calgen.load_config(root)
    sources = []
    try:
        with open(os.path.join(root, "sync.toml"), "rb") as fh:
            sources = tomllib.load(fh).get("source", [])
    except FileNotFoundError:
        pass
    local_path = a.local or os.path.join(root, "sync.local.toml")
    if os.path.isfile(local_path):
        with open(local_path, "rb") as fh:
            local = tomllib.load(fh).get("source", [])
        public = {s_["name"]: s_ for s_ in sources}
        only_local = []
        for src in local:
            if src.get("name") in public:
                # An address for a public source: the same calendar, read from its address instead of found on its page
                # (GitHub Actions keeps the addresses in a secret). Everything else, the citation included, stays the
                # public source's own; the calendar's name is still checked against the feed.
                if not src.get("feed") or set(src) - {"name", "feed"}:
                    raise SystemExit(f"sync.local.toml: {src['name']!r} names a public source: give only its feed")
                public[src["name"]]["feed"] = src["feed"]
                continue
            src["local_only"] = True
            only_local.append(src)
        local = only_local
        for src in local:
            for k in ("name", "feed", "uid_prefix", "source_text"):
                if not src.get(k):
                    raise SystemExit(f"sync.local.toml: the source {src.get('name', '?')!r} lacks {k}")
            for k in ("only", "never"):
                if not isinstance(src.get(k), list) or not src[k] or not all(isinstance(x, str) and x for x in src[k]):
                    raise SystemExit(f"sync.local.toml: the source {src['name']!r} needs `{k} = [patterns]` (a non-empty list): "
                                     "a local feed comes across only through an allowlist, with a never list beside it")
                for x in src[k]:
                    try:
                        re.compile(x)
                    except re.error as e:
                        raise SystemExit(f"sync.local.toml: {src['name']!r}: {k} pattern {x!r} is not a regular expression ({e})")
            if re.search(r"://", src["source_text"]):
                raise SystemExit(f"sync.local.toml: {src['name']!r}: source_text names the calendar in words, never its address")
        sources += local
    if not sources:
        print("No sync.toml or sync.local.toml here: this calendar has no source to follow. (sync.example.toml shows the shape.)")
        return 0
    today = a.today or dt.date.today()
    read_day = dt.date.today()
    have = existing_files(root)
    want: dict = {}
    pages: dict = {}
    total_held = []
    read_ok = set()  # sources read today: only these may retire event files
    for src in sources:
        if a.only and src["name"] != a.only:
            continue
        if src.get("feed"):
            # A local feed: its address stays in memory, and no message ever carries it.
            try:
                comps = calgen.read_ics(fetch("https://" + src["feed"].split("://", 1)[1] if "://" in src["feed"] else src["feed"]))
            except Exception:
                print(f"! {src['name']}: the local feed could not be read today")
                continue
            if not comps or (src.get("calendar") and calgen.ics_unescape(prop_val(comps[0], "X-WR-CALNAME") or "") != src["calendar"]):
                print(f"! {src['name']}: the local feed is not the calendar this source names")
                continue
            evs, held = events_from(src, comps[0], cfg, today, read_day)
            read_ok.add(src["name"])
            total_held += [(src["name"], why) for _, why in held]
            for fm, body in evs:
                want[(src["name"], fm["sync_key"])] = (fm, body)
            print(f"{src['name']}: {len(evs)} events now or ahead in {src.get('source_text') or src['calendar']!r}" + (f", {len(held)} held back" if held else ""))
            continue
        for k in ("name", "page", "calendar", "uid_prefix"):
            if not src.get(k):
                raise SystemExit(f"sync.toml: a source lacks {k}")
        if src["page"] not in pages:
            pages[src["page"]] = find_google_calendars(fetch(src["page"]))
        cal = None
        for url in pages[src["page"]]:
            try:
                comps = calgen.read_ics(fetch(url))
            except Exception:
                continue
            if comps and calgen.ics_unescape(prop_val(comps[0], "X-WR-CALNAME") or "") == src["calendar"]:
                cal = comps[0]
                break
        if cal is None:
            print(f"! {src['name']}: no public calendar named {src['calendar']!r} on {src['page']} today")
            continue
        evs, held = events_from(src, cal, cfg, today, read_day)
        read_ok.add(src["name"])
        total_held += [(src["name"], why) for _, why in held]
        for fm, body in evs:
            want[(src["name"], fm["sync_key"])] = (fm, body)
        print(f"{src['name']}: {len(evs)} events now or ahead in {src['calendar']!r}" + (f", {len(held)} held back" if held else ""))
    changes = 0
    used_paths = {v[0] for v in have.values()}
    for key, (fm, body) in sorted(want.items(), key=lambda kv: (kv[1][0]["start"], kv[1][0]["uid"])):
        old = have.get(key)
        if old:
            # Fields this file keeps by hand, and its own day of reading when nothing else changed.
            for f in old[1].get("keep", []) or []:
                if f == "body":
                    body = old[2]
                elif f in old[1]:
                    fm[f] = old[1][f]
            if old[1].get("keep"):
                fm["keep"] = old[1]["keep"]
            # A public meeting's join link is put in by hand, never read from a feed; it stays with its file.
            for f in ("flyer", "flyer_alt", "sequence", *calgen.JOIN_FIELDS):
                if f in old[1] and f not in fm:
                    fm[f] = old[1][f]
            fm_same = dict(fm)
            fm_same["source_read"] = old[1].get("source_read", fm["source_read"])
            if render_file(fm_same, body) == old[3]:
                continue
        first = fm["start"][:10]
        rel = os.path.join("events", first[:4], f"{first}-{slugify(fm['title'])[:50]}.md")
        if old:
            rel = old[0] if os.path.basename(old[0])[:10] == first else rel
        if not old and rel in used_paths:
            rel = rel[:-3] + f"-{fm['sync_key'][:4]}.md"
        new_text = render_file(fm, body)
        old_text = old[3] if old else ""
        changes += 1
        sys.stdout.writelines(difflib.unified_diff(old_text.splitlines(True), new_text.splitlines(True),
                                                   fromfile=("a/" + old[0]) if old else "/dev/null", tofile="b/" + rel))
        if a.write:
            if old and old[0] != rel:
                os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
                os.rename(os.path.join(root, old[0]), os.path.join(root, rel))
            calgen.write(os.path.join(root, rel), new_text)
        used_paths.add(rel)
    for key, (rel, fm, body, txt) in sorted(have.items()):
        if a.only and key[0] != a.only:
            continue
        # A source that could not be read today retires nothing: its events stay as they were.
        if key[0] in read_ok and key not in want:
            changes += 1
            print(f"--- {rel}: no longer on the source (or ended): moves to events/retired/")
            if a.write:
                dst = os.path.join(root, "events", "retired", os.path.relpath(rel, "events"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                os.rename(os.path.join(root, rel), dst)
    from collections import Counter
    for (name, why), n in sorted(Counter(total_held).items()):
        print(f"held back from {name}: {n} ({why})")
    print(f"{changes} file(s) {'written' if a.write else 'would change'}." + ("" if a.write else " Run with --write to apply, then check and commit."))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
