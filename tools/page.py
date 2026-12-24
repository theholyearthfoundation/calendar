"""The human pages of the calendar: index.html and one page per event. Called by calgen.build.

Every page is whole without JavaScript (times in each event's own zone); calendar.js then shows them in the
visitor's zone and adds the month view, the tag filter and the copy button. Nothing is fetched from elsewhere.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import shutil
import urllib.parse
from zoneinfo import ZoneInfo

import calgen

ESC = lambda s: html.escape(str(s), quote=True)
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
ORD = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", -1: "last", -2: "second to last"}
UTC = dt.timezone.utc


def _and(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def rule_words(ev) -> str:
    """The rule in plain English: "Every Wednesday", "On the first Friday of each month, until 31 December 2026"."""
    r = ev.rule
    if not r:
        return ""
    f, n = r["FREQ"], r.get("INTERVAL", 1)
    days = [DAYS[w] for _, w in r.get("BYDAY", [])] or [DAYS[(ev.start if not isinstance(ev.start, dt.datetime) else ev.start.date()).weekday()]]
    if f == "DAILY":
        s = "Every day" if n == 1 else f"Every {n} days"
        if r.get("BYDAY"):
            s = "Every " + _and(days)
    elif f == "WEEKLY":
        s = ("Every " if n == 1 else "Every other " if n == 2 else f"Every {n} weeks on ") + _and(days)
    elif f == "MONTHLY":
        each = "each month" if n == 1 else "every other month" if n == 2 else f"every {n} months"
        if r.get("BYDAY"):
            parts = [(f"the {ORD.get(k, str(k))} {DAYS[w]}" if k else f"every {DAYS[w]}") for k, w in r["BYDAY"]]
            s = "On " + _and(parts) + " of " + each
        elif r.get("BYMONTHDAY"):
            s = "On day " + _and([str(x) if x > 0 else f"{-x} from the end" for x in r["BYMONTHDAY"]]) + " of " + each
        else:
            d0 = ev.start if not isinstance(ev.start, dt.datetime) else ev.start.date()
            s = f"On day {d0.day} of {each}"
    else:
        d0 = ev.start if not isinstance(ev.start, dt.datetime) else ev.start.date()
        s = f"Every year on {d0.day} {d0:%B}" if n == 1 else f"Every {n} years on {d0.day} {d0:%B}"
    if "UNTIL" in r:
        u = r["UNTIL"]
        if isinstance(u, dt.datetime) and u.tzinfo:
            u = u.astimezone(ev.tz)
        u = u.date() if isinstance(u, dt.datetime) else u
        s += f", until {u.day} {u:%B %Y}"
    if "COUNT" in r:
        s += f", {r['COUNT']} times in all"
    return s


def fill(tpl: str, values: dict) -> str:
    return re.sub(r"\{\{\s*([a-z_]+)\s*\}\}", lambda m: str(values.get(m.group(1), m.group(0))), tpl)


def read_theme(root: str, name: str) -> str:
    p = os.path.join(root, "theme", name)
    if not os.path.isfile(p):
        return ""
    with open(p, encoding="utf-8") as fh:
        return fh.read()


def head(cfg: dict, title: str, desc: str, base: str, canonical: str, theme_head: str) -> str:
    key = cfg.get("theme_key", "")
    tones = f'<link rel="stylesheet" href="{base}theme/tones.css">\n' if os.path.isfile(os.path.join(cfg["_root"], "theme", "tones.css")) else ""
    icon = f'<link rel="icon" href="{base}theme/favicon.png">\n' if os.path.isfile(os.path.join(cfg["_root"], "theme", "favicon.png")) else ""
    site = cfg.get("site", {})
    kit = site.get("mode") == "kit"
    if kit:
        # The home's arrival kit, from the home's own address: it sets the light before the first paint itself, and
        # this page tells it its own name (ARRIVAL_SITE), so no file of the home's is copied or changed.
        light = ('<script>window.ARRIVAL_SITE = ' + json.dumps({"name": site.get("name", cfg["name"]), "what": site.get("what", cfg["description"])})
                 .replace("</", "<\\/") + ';</script>\n')
        attrs = f' data-arrival-site="{ESC(site.get("arrival_site", "calendar"))}" data-arrival-splash="off"'
        # The kit draws its buttons and menu with the Phosphor icon font: the calendar serves its own copy.
        light += f'<link rel="stylesheet" href="{base}phosphor/style.css">\n'
    else:
        light = ('<script>/* The light, before the first paint: the light chosen on this home\'s porch if it keeps one, else the system\'s. */\n'
                 '(function(){var d=document.documentElement,k=d.getAttribute("data-theme-key"),t=null;try{if(k)t=localStorage.getItem(k)}catch(e){}\n'
                 'if(t!=="light"&&t!=="dark"){t=window.matchMedia&&matchMedia("(prefers-color-scheme: light)").matches?"light":"dark"}d.setAttribute("data-theme",t)})();</script>\n')
        attrs = ""
    app = ESC(site.get("short_name", cfg["name"]))
    robots = '<meta name="robots" content="noindex, nofollow">\n' if site.get("index") is False else ""
    return f"""<!doctype html>
<html lang="{ESC(cfg['language'])}" data-theme-key="{ESC(key)}"{attrs}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{ESC(title)}</title>
<meta name="description" content="{ESC(desc)}">
<meta name="color-scheme" content="light dark">
<meta name="referrer" content="no-referrer">
{robots}
<link rel="canonical" href="{ESC(canonical)}">
<link rel="alternate" type="application/rss+xml" title="{ESC(cfg['name'])} (RSS)" href="{base}feeds/rss.xml">
<link rel="alternate" type="application/json" title="{ESC(cfg['name'])} (JSON)" href="{base}feeds/events.json">
<link rel="alternate" type="text/calendar" title="{ESC(cfg['name'])} (iCalendar)" href="{base}calendar.ics">
<meta name="apple-mobile-web-app-title" content="{app}">
<meta name="application-name" content="{app}">
{icon}{light}{tones}<link rel="stylesheet" href="{base}theme/theme.css">
{fill(theme_head, {'base': base})}
<link rel="stylesheet" href="{base}calendar.css">
</head>
"""


def occ_item(o: dict, ev, base: str, cfg: dict, words: dict) -> str:
    """One occurrence in the list, whole without JavaScript (its own zone's time)."""
    s = dt.datetime.fromtimestamp(o["s"] / 1000, UTC).astimezone(ev.tz)
    e = dt.datetime.fromtimestamp(o["e"] / 1000, UTC).astimezone(ev.tz)
    if ev.all_day:
        when = f'<span class="cal-time">{ESC(words["all_day"])}</span>'
    else:
        when = (f'<time class="cal-time" datetime="{s.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}" data-ms="{o["s"]}" data-end="{o["e"]}" '
                f'data-tz="{ESC(ev.tzid)}">{s:%H:%M}–{e:%H:%M}</time>'
                f'<span class="cal-own">{ESC(calgen.city(ev.tzid))}</span>')
    where = ESC(words["online"]) if ev.online else ESC(ev.where)
    status = f' <span class="cal-flag">{ESC(ev.status)}</span>' if ev.status != "confirmed" else ""
    tags = "".join(f'<span class="cal-tag">{ESC(t)}</span>' for t in ev.tags)
    acts = [f'<a href="{ESC(google_template_link(ev, cfg))}" rel="noopener">{ESC(words["google"])}</a>',
            f'<a href="{base}ics/{ESC(ev.uid)}.ics" download>{ESC(words["add"])}</a>']
    if ev.join:
        acts[:0] = [f'<a href="{ESC(ev.join)}" rel="noopener"><strong>{ESC(words["join"])}</strong></a>',
                    f'<a href="{ESC(ev.data["join_source"])}" rel="noopener">{ESC(join_from(ev, words))}</a>']
    if ev.data.get("ticketing_url"):
        acts.append(f'<a href="{ESC(ev.data["ticketing_url"])}" rel="noopener">{ESC(words["tickets"])}</a>')
    return (f'<li class="cal-item" data-uid="{ESC(ev.uid)}" data-tags="{ESC(" ".join(ev.tags))}">'
            f'<div class="cal-when">{when}</div><div class="cal-what">'
            f'<h4 class="cal-title"><a href="{base}e/{ESC(ev.uid)}/">{ESC(ev.title)}</a>{status}</h4>'
            f'<p class="cal-where">{where}</p><p class="cal-sum">{ESC(ev.summary)}</p>'
            f'<p class="cal-meta">{tags}</p><p class="cal-acts">{" ".join(acts)}</p></div></li>')


def join_from(ev, words: dict) -> str:
    """The words beside Join that lead to the page the link was read from."""
    return f"{words['join_from']} {urllib.parse.urlsplit(ev.data['join_source']).netloc.removeprefix('www.')}"


def words_of(cfg: dict) -> dict:
    w = {
        "online": "Online", "all_day": "All day", "add": "Apple, Outlook or any app (.ics)", "tickets": "Register or give",
        "more": "More, and how to join", "subscribe": "Add this calendar to yours", "upcoming": "Upcoming", "month": "Month",
        "all": "All", "back": "All events", "whats_on": "What's on", "show_more": "Show two more weeks",
        "google": "Add to Google Calendar", "nothing": "Nothing in these days.", "neighbours": "Neighbouring calendars",
        "find": "Find a gathering", "find_hint": "Title, place or tag", "clear": "Clear",
        "join": "Join", "join_from": "Link from",
    }
    w.update(cfg["words"])
    return w


def write_site(root: str, out: str, cfg: dict, events: list, doc: dict, occ: list, now: dt.datetime):
    words = words_of(cfg)
    by_uid = {e.uid: e for e in events}
    theme_head = read_theme(root, "head.html")
    header = read_theme(root, "header.html")
    footer = read_theme(root, "footer.html")
    base_url = cfg["base_url"]
    ics_abs = base_url + "calendar.ics"
    tags = sorted({t for e in events for t in e.tags})
    tz0 = cfg["default_timezone"]

    # The list without JavaScript: the next two weeks, by day in the calendar's own zone.
    horizon = now + dt.timedelta(days=14)
    upcoming = [o for o in occ if o["e"] >= now.timestamp() * 1000 and o["s"] < horizon.timestamp() * 1000]
    groups: dict[str, list] = {}
    for o in upcoming:
        ev = by_uid[o["u"]]
        day = dt.datetime.fromtimestamp(o["s"] / 1000, UTC).astimezone(ev.tz if ev.all_day else ZoneInfo(tz0)).date()
        groups.setdefault(day.isoformat(), []).append(o)
    blocks = []
    for day in sorted(groups):
        d = dt.date.fromisoformat(day)
        items = "".join(occ_item(o, by_uid[o["u"]], "", cfg, words) for o in groups[day])
        blocks.append(f'<h3 class="cal-day">{DAYS[d.weekday()]} {d.day} {d:%B}</h3><ul class="cal-items">{items}</ul>')
    list_html = "".join(blocks) or f'<p class="cal-empty">{ESC(words["nothing"])}</p>'

    tag_buttons = "".join(f'<button type="button" class="cal-chip" aria-pressed="false" data-tag="{ESC(t)}">{ESC(t)}</button>' for t in tags)
    links = "".join(f'<li><a href="{ESC(l["href"])}">{ESC(l["label"])}</a></li>' for l in cfg["links"])
    data = {
        "events": [{"uid": e.uid, "title": e.title, "tz": e.tzid, "allDay": e.all_day, "where": words["online"] if e.online else e.where,
                    "summary": e.summary, "tags": e.tags, "status": e.status, "ticket": e.data.get("ticketing_url"),
                    **({"join": e.join, "joinSource": e.data["join_source"], "joinFrom": join_from(e, words)} if e.join else {}),
                    "google": google_template_link(e, cfg)} for e in events],
        "occ": [{"u": o["u"], "s": o["s"], "e": o["e"], **({"d": o["d"]} if "d" in o else {})} for o in occ],
        "prefix": cfg["storage_prefix"],
        "zone": tz0,
        "words": {k: words[k] for k in ("online", "all_day", "add", "google", "tickets", "nothing", "show_more", "join")},
        "built": int(now.timestamp() * 1000),
    }
    data_json = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    example_note = ""
    if any(e.data.get("example") for e in events):
        example_note = '<p class="cal-example">The events shown here are examples, so the template can be seen working. A home\'s own calendar replaces them.</p>'
    remembers = remembers_block(cfg, words)
    neighbours = ""
    if cfg.get("neighbours"):
        cards = "".join(f'<li><a class="cal-neighbour" href="{ESC(n["url"])}"><strong>{ESC(n["name"])}</strong>'
                        + (f'<span>{ESC(n["note"])}</span>' if n.get("note") else "") + '</a></li>' for n in cfg["neighbours"])
        neighbours = (f'<section class="cal-neighbours" aria-labelledby="nb-h"><h2 id="nb-h">{ESC(words["neighbours"])}</h2>'
                      f'<ul class="cal-neighbour-list">{cards}</ul></section>')
    page = head(cfg, cfg["name"], cfg["description"], "", base_url, theme_head) + f"""<body class="cal-body">
<a class="cal-skip" href="#main">Skip to the calendar</a>
{fill(header, {'base': '', 'name': ESC(cfg['name']), 'home': ESC(cfg['home'])})}
<main id="main" class="cal">
<section class="cal-intro">
<p class="cal-kicker">{ESC(cfg['home'])}</p>
<h1>{ESC(cfg['name'])}</h1>
<p class="cal-lead">{ESC(cfg['description'])}</p>
{('<p class="cal-join">' + cfg['join_note'] + '</p>') if cfg['join_note'] else ''}
{example_note}
</section>
<section class="cal-board" aria-labelledby="board-h">
<div class="cal-toolbar">
<h2 id="board-h">{ESC(words['whats_on'])}</h2>
<div class="cal-views" role="group" aria-label="View" hidden>
<button type="button" class="cal-chip" aria-pressed="true" data-view="list">{ESC(words['upcoming'])}</button>
<button type="button" class="cal-chip" aria-pressed="false" data-view="month">{ESC(words['month'])}</button>
</div>
</div>
{find_block(words)}
<div class="cal-tags" role="group" aria-label="Show only" hidden>
<button type="button" class="cal-chip" aria-pressed="true" data-tag="">{ESC(words['all'])}</button>{tag_buttons}
</div>
<p class="cal-zone" id="cal-zone">Times are in each event's own zone; with JavaScript on, they are shown in yours.</p>
<p class="cal-status" id="cal-status" role="status" aria-live="polite"></p>
<div id="cal-list" class="cal-list">{list_html}</div>
<div id="cal-month" class="cal-month" hidden></div>
<p class="cal-more-wrap"><button type="button" class="cal-btn" id="cal-more" hidden>{ESC(words['show_more'])}</button></p>
</section>
{fill(read_theme(root, "after-board.html"), {'base': ''})}
<section class="cal-subscribe" aria-labelledby="sub-h">
<h2 id="sub-h">{ESC(words['subscribe'])}</h2>
<p>Follow the whole calendar in your own app, and it stays up to date as this calendar changes. Each step is the one the app's own help gives.</p>
<p class="cal-addr"><label for="cal-addr">The calendar's address:</label> <input id="cal-addr" readonly value="{ESC(ics_abs)}" spellcheck="false"> <button type="button" class="cal-btn" data-copy="{ESC(ics_abs)}" hidden>Copy the address</button> <span role="status" class="cal-copied" aria-live="polite"></span></p>
<ol class="cal-follow">
<li><strong>Google Calendar.</strong> Copy the address, open <a href="https://calendar.google.com/calendar/u/0/r/settings/addbyurl" rel="noopener">Google Calendar's "From URL"</a> (Other calendars › Add › From URL, on a computer), paste it, and choose Add calendar.</li>
<li><strong>Apple Calendar.</strong> On an iPhone or iPad, tap <a href="{ESC(ics_abs)}">this calendar's address</a>; or in Calendar choose Add Calendar › Add Subscription Calendar and paste it. On a Mac, add it as a calendar subscription.</li>
<li><strong>Outlook.</strong> In <a href="https://outlook.live.com/calendar/" rel="noopener">Outlook's calendar</a>, choose Add calendar › Subscribe from web, paste the address, and choose Import.</li>
<li><strong>Any other app:</strong> the .ics feed, <a href="calendar.ics">calendar.ics</a>, at the address above.</li>
</ol>
<p class="cal-note">The .ics feed is a plain calendar file: it works in Apple Calendar, Outlook, Thunderbird and most mail apps, not only on Apple devices.</p>
<p class="cal-note cal-less">Want less than the whole calendar? Each gathering's own .ics ("Apple, Outlook or any app" beside it) adds just that one gathering, and nothing else.</p>
<p class="cal-feeds">For other sites: <a href="feeds/events.json">events.json</a> · <a href="feeds/rss.xml">rss.xml</a> · <a href="calendar.ics">calendar.ics</a></p>
</section>
{neighbours}
</main>
<footer class="cal-foot">
<div class="cal-foot-in">
{remembers}
{('<ul class="cal-links">' + links + '</ul>') if links else ''}
<p class="cal-built">Built {now:%-d %B %Y}. Each event names the public page it was read from. {ESC(cfg['home'])} keeps this calendar on GitHub; the code is the calendar template.</p>
</div>
</footer>
{fill(footer, {'base': '', 'name': ESC(cfg['name']), 'home': ESC(cfg['home'])})}
<script type="application/json" id="cal-data">{data_json}</script>
<script src="calendar.js" defer></script>
</body>
</html>
"""
    calgen.write(os.path.join(out, "index.html"), page)

    for ev in events:
        write_event_page(root, out, cfg, ev, doc, theme_head, header, footer, words, now)

    # Static files: the stylesheet and script, the home's theme, the flyers.
    for f in ("calendar.css", "calendar.js"):
        shutil.copyfile(os.path.join(calgen.HERE, "web", f), os.path.join(out, f))
    if cfg.get("site", {}).get("mode") == "kit":
        os.makedirs(os.path.join(out, "phosphor"), exist_ok=True)
        for f in os.listdir(os.path.join(calgen.HERE, "web", "phosphor")):
            shutil.copyfile(os.path.join(calgen.HERE, "web", "phosphor", f), os.path.join(out, "phosphor", f))
    tdir = os.path.join(root, "theme")
    if os.path.isdir(tdir):
        # The home's look, its folders included (an art bar's pictures, say); never its HTML pieces, which are read above.
        for dirpath, _, files in os.walk(tdir):
            for f in files:
                if f.endswith((".css", ".png", ".svg", ".webp", ".ico", ".jpg", ".jpeg", ".js", ".avif", ".gif", ".woff2", ".woff")):
                    dst = os.path.join(out, "theme", os.path.relpath(os.path.join(dirpath, f), tdir))
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copyfile(os.path.join(dirpath, f), dst)
    adir = os.path.join(root, "assets")
    if os.path.isdir(adir):
        for dirpath, _, files in os.walk(adir):
            for f in files:
                if f.startswith(".") or f.lower() == "readme.md":
                    continue
                src = os.path.join(dirpath, f)
                dst = os.path.join(out, os.path.relpath(src, root))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(src, dst)
    nf = os.path.join(out, "404.html")
    calgen.write(nf, head(cfg, "Not here", cfg["description"], cfg["base_url"], cfg["base_url"], theme_head).replace(
        'href="theme/', f'href="{cfg["base_url"]}theme/').replace('href="calendar.css', f'href="{cfg["base_url"]}calendar.css') +
        f'<body class="cal-body"><main id="main" class="cal"><h1>This page is not here.</h1><p><a href="{ESC(cfg["base_url"])}">{ESC(cfg["name"])}</a></p></main></body></html>\n')


def find_block(words: dict) -> str:
    """The search field at the top of the board. Hidden until calendar.js shows it: without JavaScript the whole list
    simply shows. What is typed is never kept, sent or written into the address."""
    return (f'<div class="cal-find" role="search" hidden>'
            f'<label class="cal-find-label" for="cal-find">{ESC(words["find"])}</label>'
            f'<div class="cal-find-row"><input id="cal-find" class="cal-find-input" type="search" autocomplete="off" '
            f'autocapitalize="off" spellcheck="false" enterkeyhint="search" placeholder="{ESC(words["find_hint"])}" '
            f'aria-describedby="cal-find-count">'
            f'<button type="button" class="cal-btn cal-find-clear" hidden>{ESC(words["clear"])}</button></div>'
            f'<p class="cal-find-count" id="cal-find-count" role="status" aria-live="polite"></p></div>')


def remembers_block(cfg: dict, words: dict) -> str:
    key = cfg["storage_prefix"] + "view"
    extra = ""
    if cfg.get("theme_key"):
        extra = (f" It also reads, and never changes, the light you chose on this home's other pages "
                 f"(<code>{ESC(cfg['theme_key'])}</code>), so this page opens the same way.")
    if cfg.get("site", {}).get("mode") == "kit":
        extra += (" The bar at the top is this home's own: it keeps your light, motion and the like under this home's own "
                  "names, as every page here does, and the home's other pages list them in the cookie in their corner.")
    return f"""<details class="cal-remembers">
<summary>What this calendar remembers</summary>
<p>One thing, and only on this device: whether you last chose the list or the month, under the name <code>{ESC(key)}</code> in this browser's own storage.{extra}</p>
<p>Nothing is sent anywhere. Every file this page needs comes from this address: there are no trackers, no forms and no cookies.</p>
<p class="cal-gpc" hidden>This browser sends the Global Privacy Control signal, so this calendar keeps nothing at all.</p>
<p><button type="button" class="cal-btn" data-forget hidden>Forget my choice</button> <span role="status" aria-live="polite" data-forget-status></span></p>
</details>"""


def google_template_link(ev, cfg: dict) -> str:
    if ev.all_day:
        dates = f"{ev.start:%Y%m%d}/{ev.end + dt.timedelta(days=1):%Y%m%d}"
    else:
        dates = f"{ev.start:%Y%m%dT%H%M%S}/{ev.end:%Y%m%dT%H%M%S}"
    q = {"action": "TEMPLATE", "text": ev.title, "dates": dates, "details": calgen.event_description(ev, cfg),
         "location": "Online" if ev.online else ev.where}
    if not ev.all_day:
        q["ctz"] = ev.tzid
    if ev.rule:
        q["recur"] = "RRULE:" + calgen.rrule_text(ev.rule, ev.tz, ev.all_day)
    return "https://calendar.google.com/calendar/render?" + urllib.parse.urlencode(q)


def write_event_page(root, out, cfg, ev, doc, theme_head, header, footer, words, now):
    base = "../../"
    d = next(x for x in doc["events"] if x["uid"] == ev.uid)
    nexts = []
    for o in d["next"]:
        s = dt.datetime.strptime(o["start"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        e = dt.datetime.strptime(o["end"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        sl, el = s.astimezone(ev.tz), e.astimezone(ev.tz)
        if ev.all_day:
            last = (el - dt.timedelta(days=1)).date()
            label = f"{DAYS[sl.weekday()]} {sl.day} {sl:%B %Y}" + (f" to {DAYS[last.weekday()]} {last.day} {last:%B %Y}" if last != sl.date() else "")
            nexts.append(f'<li><span class="cal-time">{ESC(label)}</span></li>')
        else:
            label = f"{DAYS[sl.weekday()]} {sl.day} {sl:%B %Y}, {sl:%H:%M}–{el:%H:%M}" if sl.date() == el.date() else \
                f"{DAYS[sl.weekday()]} {sl.day} {sl:%B %Y}, {sl:%H:%M} to {DAYS[el.weekday()]} {el.day} {el:%B}, {el:%H:%M}"
            nexts.append(f'<li><time class="cal-time cal-long" datetime="{o["start"]}" data-ms="{int(s.timestamp()*1000)}" '
                         f'data-end="{int(e.timestamp()*1000)}" data-tz="{ESC(ev.tzid)}">{ESC(label)}</time> '
                         f'<span class="cal-own">{ESC(calgen.city(ev.tzid))}</span></li>')
    rule = rule_words(ev)
    flyer = ""
    if ev.data.get("flyer"):
        flyer = f'<figure class="cal-flyer"><img src="{base}{ESC(ev.data["flyer"])}" alt="{ESC(ev.data["flyer_alt"])}" loading="lazy"></figure>'
    acts = [f'<li><a class="cal-btn cal-btn-main" href="{ESC(google_template_link(ev, cfg))}" rel="noopener">{ESC(words["google"])}</a></li>',
            f'<li><a class="cal-btn" href="{base}ics/{ESC(ev.uid)}.ics" download>{ESC(words["add"])}</a></li>']
    join = ""
    if ev.join:
        at = urllib.parse.urlsplit(ev.data["join_source"])
        src_name = (at.netloc + at.path).removeprefix("www.").rstrip("/")
        join = (f'<dt>{ESC(words["join"])}</dt><dd><p><a class="cal-btn cal-btn-main" href="{ESC(ev.join)}" rel="noopener">{ESC(words["join"])}</a></p>'
                f'<p class="cal-note">{ESC(calgen.join_credit(ev))}: <a href="{ESC(ev.data["join_source"])}">{ESC(src_name)}</a>.</p></dd>')
    if ev.data.get("ticketing_url"):
        acts.append(f'<li><a class="cal-btn" href="{ESC(ev.data["ticketing_url"])}" rel="noopener">{ESC(words["tickets"])}</a></li>')
    if ev.data.get("more_url"):
        acts.append(f'<li><a class="cal-btn" href="{ESC(ev.data["more_url"])}" rel="noopener">{ESC(words["more"])}</a></li>')
    status = f'<p class="cal-flag cal-flag-big">{ESC(ev.status.capitalize())}</p>' if ev.status != "confirmed" else ""
    where = ESC(words["online"]) if ev.online else ESC(ev.where)
    src_note = f" ({ESC(ev.data['source_note'])})" if ev.data.get("source_note") else ""
    rd = ev.data["_source_read"]
    src = ev.data["source"]
    if "://" in src:
        parts = urllib.parse.urlsplit(src)
        source_html = f'<a href="{ESC(src)}">{ESC(parts.netloc + parts.path)}</a>'
    else:
        source_html = ESC(src)
    body = calgen.md_to_html(ev.body)
    data = {"events": [], "occ": [], "prefix": cfg["storage_prefix"], "zone": cfg["default_timezone"], "words": {}, "built": 0}
    page = head(cfg, f"{ev.title} · {cfg['name']}", ev.summary, base, calgen.event_url(ev, cfg), theme_head) + f"""<body class="cal-body cal-event-page">
<a class="cal-skip" href="#main">Skip to the event</a>
{fill(header, {'base': base, 'name': ESC(cfg['name']), 'home': ESC(cfg['home'])})}
<main id="main" class="cal">
<p class="cal-back"><a href="{base}">← {ESC(words['back'])}</a></p>
<article class="cal-event">
<p class="cal-kicker">{ESC(cfg['name'])}</p>
<h1>{ESC(ev.title)}</h1>
{status}
<p class="cal-lead">{ESC(ev.summary)}</p>
<dl class="cal-facts">
<dt>When</dt><dd>{('<p class="cal-rule">' + ESC(rule) + '</p>') if rule else ''}<ul class="cal-next">{''.join(nexts) or '<li>' + ESC(words['nothing']) + '</li>'}</ul><p class="cal-zone-note" data-zone-note>Times in {ESC(calgen.city(ev.tzid))} time ({ESC(ev.tzid)}).</p></dd>
<dt>Where</dt><dd>{where}</dd>
{join}
{('<dt>Tags</dt><dd>' + ''.join(f'<span class="cal-tag">{ESC(t)}</span>' for t in ev.tags) + '</dd>') if ev.tags else ''}
</dl>
<ul class="cal-event-acts">{''.join(acts)}</ul>
<p class="cal-note cal-less">The .ics here adds just this one gathering to your calendar, not the whole calendar.</p>
{flyer}
{('<div class="cal-body-text">' + body + '</div>') if body else ''}
<p class="cal-source">Read from {source_html}{src_note} on {rd.day} {rd:%B %Y}.</p>
</article>
</main>
<footer class="cal-foot"><div class="cal-foot-in">{remembers_block(cfg, words)}</div></footer>
{fill(footer, {'base': base, 'name': ESC(cfg['name']), 'home': ESC(cfg['home'])})}
<script type="application/json" id="cal-data">{json.dumps(data)}</script>
<script src="{base}calendar.js" defer></script>
</body>
</html>
"""
    calgen.write(os.path.join(out, "e", ev.uid, "index.html"), page)
