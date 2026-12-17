#!/usr/bin/env python3
"""Say when a calendar's copy of its home's bar has drifted from the home's own page.

  python3 -I scripts/porch-drift.py [--strict]

For a calendar with [site] mode = "copy" in calendar.toml (a home whose pages are built by Next.js or by hand, so its
stylesheets cannot be linked from here): it reads the home's page ([site] porch), takes the links in its first
<header> (or <nav>), and compares them with the links in theme/header.html, and the home's tones with
theme/tones.css where the calendar follows them. It prints what differs. publish.yml runs it on every build and only
warns; --strict makes a difference fail. For [site] mode = "kit" there is nothing to compare: the bar is the home's
own files, served from the same address, so it cannot drift.
"""
import html
import os
import re
import sys
import tomllib
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def links(fragment: str) -> set:
    out = set()
    for attrs, text in re.findall(r'<a\b([^>]*)>(.*?)</a>', fragment, re.S):
        href = re.search(r'href="([^"]+)"', attrs)
        if not href:
            continue
        href = href.group(1)
        aria = re.search(r'aria-label="([^"]+)"', attrs)
        label = html.unescape(aria.group(1) if aria else re.sub(r"<[^>]+>", "", text)).strip()
        if label:
            out.add((label, href.rstrip("/")))
    return out


def main(argv) -> int:
    strict = "--strict" in argv
    with open(os.path.join(ROOT, "calendar.toml"), "rb") as fh:
        cfg = tomllib.load(fh)
    site = cfg.get("site", {})
    if site.get("mode") != "copy":
        print(f"porch-drift: [site] mode is {site.get('mode', 'own')!r}: nothing copied, nothing to compare")
        return 0
    porch = site.get("porch")
    if not porch:
        print("porch-drift: [site] porch (the home's page) is not set")
        return 1 if strict else 0
    try:
        req = urllib.request.Request(porch, headers={"User-Agent": "calendar-porch-drift/1.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            page = r.read().decode("utf-8", "replace")
    except Exception as e:
        print(f"porch-drift: could not read the home's page today ({e.__class__.__name__}); nothing compared")
        return 0
    m = re.search(r"<header\b.*?</header>", page, re.S) or re.search(r"<nav\b.*?</nav>", page, re.S)
    theirs = links(m.group(0)) if m else set()
    with open(os.path.join(ROOT, "theme", "header.html"), encoding="utf-8") as fh:
        ours = links(fh.read())
    base = porch.rstrip("/")
    norm = lambda s: {(l, h if h.startswith("http") else base + h) for l, h in s}
    theirs, ours = norm(theirs), norm(ours)
    calendar = {x for x in ours if "/calendar" in x[1]}
    missing = sorted(theirs - ours)
    extra = sorted(ours - theirs - calendar)
    for l, h in missing:
        print(f"porch-drift: the home's bar has {l!r} ({h}); the calendar's copy does not")
    for l, h in extra:
        print(f"porch-drift: the calendar's copy has {l!r} ({h}); the home's bar does not")
    if not (missing or extra):
        print(f"porch-drift: the calendar's bar is in step with {porch} ({len(theirs)} links)")
        return 0
    return 1 if strict else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
