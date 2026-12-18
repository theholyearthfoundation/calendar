#!/usr/bin/env python3
"""Lay a calendar for one home out of this template, in that home's tones.

  python3 -I tools/stamp.py <org> <name> <tones file> [--dest DIR] [--theme-only]

<org> is the GitHub organisation (the calendar will live at https://<org>.github.io/calendar/), <name> the
calendar's title, and <tones file> a small TOML file: the home's four shades from my-template's TONES.md and its
porch's address, links and (where the porch carries the arrival kit) its tokens stylesheet. tones/ has examples.
With --theme-only it rewrites theme/ in DIR and nothing else (to follow a porch whose tones changed).
"""
from __future__ import annotations

import argparse
import html
import os
import re
import shutil
import subprocess
import sys
import tomllib

TEMPLATE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COPY = ["tools", "scripts", ".github", ".githooks", "tests", "SCHEMA.md", "FEEDS.md", "DOWNSTREAM.md", "LICENSE",
        ".gitignore", ".nojekyll", "sync.example.toml"]
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def theme_css(t: dict, porch: dict) -> str:
    tones = t["tones"]
    for k in ("primary", "deep", "mid", "tint"):
        if not HEX.match(tones.get(k, "")):
            raise SystemExit(f"tones file: [tones] {k} must be a colour such as #5b2bb5")
    on_dark = tones.get("on_dark") or "color-mix(in oklab, var(--tone-tint) 55%, var(--tone-primary))"
    name = t.get("family", "this home's family")
    return f"""/* {porch.get('name', 'This home')}'s calendar: its colours. Written by tools/stamp.py from {name}
   (my-template's TONES.md: primary, deep, mid, tint). Every other colour is mixed from these four, once for the dark
   and once for the light. Where theme/head.html loads the porch's own tokens (the arrival kit's org.css, from the
   same address), the porch's values win: this file is what the calendar wears when it stands alone. */
:root {{
  --tone-primary: {tones['primary']};
  --tone-deep: {tones['deep']};
  --tone-mid: {tones['mid']};
  --tone-tint: {tones['tint']};
  --tone-on-dark: {on_dark};
  --cal-radius: {t.get('shape', {}).get('radius', '14px')};
  --font-heading: {t.get('fonts', {}).get('heading', 'ui-serif, "Iowan Old Style", Georgia, serif')};
  --font-body: {t.get('fonts', {}).get('body', 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif')};
}}
:root {{
  color-scheme: dark;
  --background: color-mix(in oklab, var(--tone-deep) 38%, #07070b);
  --foreground: color-mix(in oklab, var(--tone-tint) 86%, white);
  --heading: color-mix(in oklab, var(--tone-tint) 55%, white);
  --muted: color-mix(in oklab, var(--tone-tint) 66%, #6b6b78);
  --surface: color-mix(in oklab, var(--tone-deep) 52%, #0d0d14);
  --surface-muted: color-mix(in oklab, var(--tone-deep) 70%, #1c1c26);
  --border: color-mix(in oklab, var(--tone-on-dark) 28%, #14141c);
  --accent: var(--tone-on-dark);
  --accent-strong: color-mix(in oklab, var(--tone-on-dark) 65%, white);
  --on-accent: color-mix(in oklab, var(--tone-deep) 55%, black);
}}
:root[data-theme="light"] {{
  color-scheme: light;
  --background: color-mix(in oklab, var(--tone-tint) 32%, white);
  --foreground: color-mix(in oklab, var(--tone-deep) 42%, black);
  --heading: color-mix(in oklab, var(--tone-deep) 75%, black);
  --muted: color-mix(in oklab, var(--tone-deep) 45%, #5a5a5a);
  --surface: #ffffff;
  --surface-muted: color-mix(in oklab, var(--tone-tint) 70%, white);
  --border: color-mix(in oklab, var(--tone-mid) 24%, white);
  --accent: color-mix(in oklab, var(--tone-primary) 62%, var(--tone-deep));
  --accent-strong: var(--tone-deep);
  --on-accent: #ffffff;
}}
@media (prefers-color-scheme: light) {{
  :root:not([data-theme]) {{
    color-scheme: light;
    --background: color-mix(in oklab, var(--tone-tint) 32%, white);
    --foreground: color-mix(in oklab, var(--tone-deep) 42%, black);
    --heading: color-mix(in oklab, var(--tone-deep) 75%, black);
    --muted: color-mix(in oklab, var(--tone-deep) 45%, #5a5a5a);
    --surface: #ffffff;
    --surface-muted: color-mix(in oklab, var(--tone-tint) 70%, white);
    --border: color-mix(in oklab, var(--tone-mid) 24%, white);
    --accent: color-mix(in oklab, var(--tone-primary) 62%, var(--tone-deep));
    --accent-strong: var(--tone-deep);
    --on-accent: #ffffff;
  }}
}}

/* The top bar: the porch's name and its ways around, one row that wraps on a phone. */
.cal-top {{ border-bottom: 1px solid var(--border); background: var(--surface); }}
.cal-top-in {{ max-width: 68rem; margin: 0 auto; padding: 0.6rem clamp(1rem, 4vw, 2.5rem); display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.4rem 1.2rem; }}
.cal-brand {{ display: inline-flex; align-items: center; gap: 0.55rem; font-family: var(--font-heading); font-size: 1.15rem; font-weight: 600; color: var(--heading); text-decoration: none; min-height: 2.75rem; }}
.cal-body a.cal-brand {{ color: var(--heading); }}
.cal-brand img {{ width: 28px; height: 28px; border-radius: 6px; }}
.cal-nav ul {{ list-style: none; display: flex; flex-wrap: wrap; gap: 0.1rem 1rem; margin: 0; padding: 0; }}
.cal-nav a {{ display: inline-flex; align-items: center; min-height: 2.75rem; color: var(--foreground); text-decoration: none; font-size: 0.95rem; }}
.cal-nav a:hover {{ color: var(--accent); text-decoration: underline; }}
.cal-nav a[aria-current="page"] {{ color: var(--accent); text-decoration: underline; text-decoration-thickness: 2px; text-underline-offset: 0.35em; }}
"""


def theme_css_follow(t: dict, porch: dict) -> str:
    """For a porch built from the gift-home template (a Next.js site whose src/data/site.ts holds six tones): the
    same names and the same mixing as its globals.css, so nothing is copied in. scripts/follow-porch.py writes
    theme/tones.css from the porch itself, and publish.yml runs it before each build."""
    return f"""/* {porch.get('name', 'This home')}'s calendar wears its porch's colours. No colour value is written here:
   the six --tone-* values come from theme/tones.css, which scripts/follow-porch.py takes from the porch's own
   src/data/site.ts ({porch.get('follow', '')}). Below is the porch's own mixing (its src/app/globals.css),
   once for light and once for dark, then the names the calendar's stylesheet uses. */
:root {{
  color-scheme: light;
  --ground: color-mix(in oklab, var(--tone-tint) 28%, white);
  --surface: color-mix(in oklab, var(--tone-tint) 80%, white);
  --ink: color-mix(in oklab, var(--tone-deep) 36%, black);
  --ink-soft: color-mix(in oklab, var(--ink) 72%, var(--ground));
  --accent: var(--tone-primary);
  --accent-ink: var(--tone-mid);
  --accent-shade: var(--tone-mid);
  --rule: color-mix(in oklab, var(--tone-mid) 22%, var(--ground));
  --night: color-mix(in oklab, var(--tone-deep) 50%, black);
  --cal-radius: {t.get('shape', {}).get('radius', '4px')};
  --font-heading: {t.get('fonts', {}).get('heading', 'Cairo, system-ui, -apple-system, "Segoe UI", sans-serif')};
  --font-body: {t.get('fonts', {}).get('body', 'Nunito, system-ui, -apple-system, "Segoe UI", sans-serif')};
  --ribbon-w: 2.25rem;
  --ribbon-h: clamp(5rem, 14svh, 8rem);
  --cal-h1-weight: 400;
}}
:root[data-theme="dark"] {{
  color-scheme: dark;
  --ground: var(--night);
  --surface: color-mix(in oklab, var(--tone-deep) 64%, black);
  --ink: color-mix(in oklab, var(--tone-tint) 90%, white);
  --ink-soft: color-mix(in oklab, var(--ink) 66%, var(--ground));
  --accent: var(--tone-on-dark);
  --accent-ink: var(--tone-on-dark-soft);
  --accent-shade: var(--tone-primary);
  --rule: color-mix(in oklab, var(--tone-on-dark) 24%, var(--ground));
}}
@media (prefers-color-scheme: dark) {{
  :root:not([data-theme]) {{
    color-scheme: dark;
    --ground: var(--night);
    --surface: color-mix(in oklab, var(--tone-deep) 64%, black);
    --ink: color-mix(in oklab, var(--tone-tint) 90%, white);
    --ink-soft: color-mix(in oklab, var(--ink) 66%, var(--ground));
    --accent: var(--tone-on-dark);
    --accent-ink: var(--tone-on-dark-soft);
    --accent-shade: var(--tone-primary);
    --rule: color-mix(in oklab, var(--tone-on-dark) 24%, var(--ground));
  }}
}}
:root {{
  --background: var(--ground);
  --foreground: var(--ink);
  --heading: var(--ink);
  --muted: var(--ink-soft);
  --surface-muted: color-mix(in oklab, var(--surface) 60%, var(--ground));
  --border: var(--rule);
  --accent-strong: var(--accent-ink);
  --on-accent: var(--ground);
}}

/* The porch's bookmark: a ribbon hanging from the top edge, still. */
.cal-top {{ position: relative; }}
.cal-ribbon {{ position: absolute; top: 0; left: clamp(1rem, 4vw, 2.5rem); width: var(--ribbon-w); height: var(--ribbon-h);
  background: linear-gradient(to right, var(--accent-shade) 0 22%, var(--accent) 22% 100%);
  clip-path: polygon(0 0, 100% 0, 100% 100%, 50% calc(100% - 0.85rem), 0 100%); pointer-events: none; }}
.cal-top-in {{ max-width: 68rem; margin: 0 auto; padding: 0.9rem clamp(1rem, 4vw, 2.5rem) 0.9rem calc(clamp(1rem, 4vw, 2.5rem) + var(--ribbon-w) + 1.25rem);
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.4rem 1.4rem; min-height: 4.5rem; }}
.cal-brand {{ display: inline-flex; align-items: center; gap: 0.55rem; font-family: var(--font-heading); font-size: 1.25rem; color: var(--ink); text-decoration: none; min-height: 2.75rem; }}
.cal-body a.cal-brand {{ color: var(--ink); }}
.cal-brand img {{ width: 30px; height: 30px; }}
.cal-nav ul {{ list-style: none; display: flex; flex-wrap: wrap; gap: 0.1rem 1.25rem; margin: 0; padding: 0; }}
.cal-nav a {{ display: inline-flex; align-items: center; min-height: 2.75rem; color: var(--ink-soft); text-decoration: none; font-size: 0.9375rem; }}
.cal-nav a:hover {{ color: var(--ink); }}
.cal-nav a[aria-current="page"] {{ color: var(--ink); text-decoration: underline; text-decoration-color: var(--accent); text-decoration-thickness: 2px; text-underline-offset: 0.35em; }}
.cal .cal-intro {{ padding-top: calc(var(--ribbon-h) - 4.5rem + 1.25rem); }}
.cal h1, .cal h2, .cal h3 {{ font-weight: 400; }}
"""


KIT_CSS = """
/* The home's own bar (its arrival kit, from the home's own address). The kit draws the menu, the light and motion
   controls, search and the welcome guide; this only lays the row out, as the home's pages do. */
.cal-kit-top { position: sticky; top: 0; z-index: 30; background: color-mix(in srgb, var(--background) 88%, transparent);
  backdrop-filter: blur(10px); border-bottom: 1px solid var(--border); }
.cal-kit-top .cal-top-in { max-width: 68rem; margin: 0 auto; padding: 0.4rem clamp(1rem, 4vw, 2.5rem); display: flex;
  flex-wrap: nowrap; align-items: center; gap: 0.8rem; min-height: 3.5rem; }
.cal-kit-top .cal-brand { flex: none; }
/* On a phone the brand takes its own row, so nothing is pushed off the screen. */
@media (max-width: 40rem) { .cal-kit-top .cal-top-in { flex-wrap: wrap; } }
.cal-kit-top arrival-nav { flex: 1 1 auto; min-width: 0; }
.cal-kit-top .cal-fallback-nav { flex: 1 1 auto; }
.cal-kit-top arrival-nav:defined + .cal-fallback-nav { display: none; }
.cal-kit-foot { max-width: 68rem; margin: 0 auto; padding: 0 clamp(1rem, 4vw, 2.5rem); }
"""


def kit_header_html(porch: dict) -> str:
    mark = porch.get("mark", "")
    img = f'<img src="{html.escape(mark)}" alt="" width="28" height="28">' if mark else ""
    items = "".join(f'<li><a href="{html.escape(l["href"])}"' + (' aria-current="page"' if l.get("current") else "")
                    + f'>{html.escape(l["label"])}</a></li>' for l in porch.get("links", []))
    return (f'<header class="cal-top cal-kit-top"><div class="cal-top-in">'
            f'<a class="cal-brand" href="{html.escape(porch["url"])}">{img}<span>{html.escape(porch.get("name", ""))}</span></a>'
            f'<arrival-nav></arrival-nav>'
            f'<nav class="cal-nav cal-fallback-nav" aria-label="{html.escape(porch.get("nav_label", "Ways around"))}"><ul>{items}</ul></nav>'
            f'<arrival-controls></arrival-controls></div></header>\n')


def header_html(porch: dict) -> str:
    mark = porch.get("mark", "")
    img = f'<img src="{html.escape(mark)}" alt="" width="28" height="28">' if mark else ""
    items = []
    for l in porch.get("links", []):
        cur = ' aria-current="page"' if l.get("current") else ""
        items.append(f'<li><a href="{html.escape(l["href"])}"{cur}>{html.escape(l["label"])}</a></li>')
    ribbon = '<div class="cal-ribbon" aria-hidden="true"></div>' if porch.get("follow") else ""
    return (f'<header class="cal-top">{ribbon}<div class="cal-top-in">'
            f'<a class="cal-brand" href="{html.escape(porch["url"])}">{img}<span>{html.escape(porch.get("name", ""))}</span></a>'
            f'<nav class="cal-nav" aria-label="{html.escape(porch.get("nav_label", "Ways around"))}"><ul>{"".join(items)}</ul></nav>'
            f'</div></header>\n')


def footer_html(porch: dict) -> str:
    line = porch.get("footer", "")
    return f'<p class="cal-foot-line">{html.escape(line)}</p>\n' if line else ""


def write_theme(dest: str, t: dict):
    porch = t.get("porch", {})
    if not porch.get("url"):
        raise SystemExit("tones file: [porch] url is required")
    os.makedirs(os.path.join(dest, "theme"), exist_ok=True)
    with open(os.path.join(dest, "theme", "theme.css"), "w", encoding="utf-8") as fh:
        fh.write(theme_css_follow(t, porch) if porch.get("follow") else theme_css(t, porch))
    if porch.get("follow"):
        with open(os.path.join(dest, "theme", "follow.txt"), "w", encoding="utf-8") as fh:
            fh.write(porch["follow"] + "\n")
        import subprocess as sp
        sp.run([sys.executable, "-I", os.path.join(TEMPLATE, "scripts", "follow-porch.py"), porch["follow"],
                "--out", os.path.join(dest, "theme", "tones.css")], check=False)
    kit = bool(porch.get("kit"))
    with open(os.path.join(dest, "theme", "header.html"), "w", encoding="utf-8") as fh:
        fh.write(kit_header_html(porch) if kit else header_html(porch))
    with open(os.path.join(dest, "theme", "footer.html"), "w", encoding="utf-8") as fh:
        fh.write('<div class="cal-kit-foot"><arrival-footer></arrival-footer></div>\n' if kit else footer_html(porch))
    if kit:
        with open(os.path.join(dest, "theme", "theme.css"), "a", encoding="utf-8") as fh:
            fh.write(KIT_CSS)
    head = ""
    if kit:
        head = ("<!-- The home's arrival kit, from the home's own address (nothing copied: it cannot drift). -->\n"
                '<link rel="stylesheet" href="/arrival/arrival.css">\n<link rel="stylesheet" href="/arrival/org.css">\n'
                '<script src="/arrival/org.js"></script>\n<script src="/arrival/arrival.js"></script>\n')
    elif porch.get("kit_css"):
        head = (f'<!-- The porch\'s own tokens, from the same address (the arrival kit): its values win over theme.css. -->\n'
                f'<link rel="stylesheet" href="{html.escape(porch["kit_css"])}">\n')
    with open(os.path.join(dest, "theme", "head.html"), "w", encoding="utf-8") as fh:
        fh.write(head)


def toml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("org")
    ap.add_argument("name")
    ap.add_argument("tones")
    ap.add_argument("--dest")
    ap.add_argument("--theme-only", action="store_true")
    a = ap.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", a.org):
        raise SystemExit(f"{a.org!r} is not a GitHub organisation name")
    with open(a.tones, "rb") as fh:
        t = tomllib.load(fh)
    dest = os.path.abspath(a.dest or os.path.expanduser(f"~/{a.org}/calendar"))
    if a.theme_only:
        write_theme(dest, t)
        print(f"theme/ rewritten in {dest}")
        return 0
    if os.path.exists(dest) and os.listdir(dest):
        raise SystemExit(f"{dest} already has files: stamp lays a calendar only into an empty folder")
    os.makedirs(dest, exist_ok=True)
    for item in COPY:
        src = os.path.join(TEMPLATE, item)
        if not os.path.exists(src):
            continue
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(dest, item), ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tones"))
        else:
            shutil.copy2(src, os.path.join(dest, item))
    for d in ("events", "assets"):
        os.makedirs(os.path.join(dest, d), exist_ok=True)
    with open(os.path.join(TEMPLATE, "events", "README.md"), encoding="utf-8") as fh:
        readme = fh.read()
    with open(os.path.join(dest, "events", "README.md"), "w", encoding="utf-8") as fh:
        fh.write(readme)
    with open(os.path.join(dest, "assets", "README.md"), "w", encoding="utf-8") as fh:
        fh.write("# Flyers\n\nOne image per flyer, named after its event file (`2026-12-20-weekly-assembly.jpg`). "
                 "An event names it in `flyer:` and says what it shows in `flyer_alt:`.\n")
    cal = t.get("calendar", {})
    porch = t.get("porch", {})
    base = f"https://{a.org.lower()}.github.io/calendar/"
    lines = [
        "# This calendar. The template's README says what each line does.",
        "[calendar]",
        f"name = {toml_str(a.name)}",
        f"home = {toml_str(cal.get('home', a.org))}",
        f"description = {toml_str(cal.get('description', 'Upcoming gatherings, in your own calendar app if you like.'))}",
        f"base_url = {toml_str(base)}",
        f"default_timezone = {toml_str(cal.get('timezone', 'America/New_York'))}",
        f"id_domain = {toml_str(a.org.lower() + '.github.io')}",
        f"storage_prefix = {toml_str(cal.get('storage_prefix', a.org.lower() + '-calendar-'))}",
        f"language = {toml_str(cal.get('language', 'en'))}",
        f"theme_key = {toml_str(porch.get('theme_key', ''))}",
        f"join_note = {toml_str(cal.get('join_note', ''))}",
        "",
        "[site]",
        "# How this calendar wears its home: kit (the home's arrival kit, from its own address), copy (a small copy of",
        "# the home's bar in theme/, checked by scripts/porch-drift.py), or own. README.md, \"Wearing a home's site\".",
        f"mode = {toml_str('kit' if porch.get('kit') else ('copy' if porch.get('follow') or porch.get('copy') else 'own'))}",
        f"porch = {toml_str(porch.get('url', ''))}",
        f"short_name = {toml_str(a.name)}",
        "",
        "[window]",
        "past_days = 7",
        "future_days = 400",
        "",
        "[privacy]",
        "# Patterns (regular expressions) no event may carry, on top of the template's own: join links, passcodes,",
        "# email addresses and phone numbers are always refused.",
        "forbid = []",
        "",
    ]
    for l in cal.get("links", []):
        lines += ["[[links]]", f"label = {toml_str(l['label'])}", f"href = {toml_str(l['href'])}", ""]
    with open(os.path.join(dest, "calendar.toml"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    write_theme(dest, t)
    with open(os.path.join(TEMPLATE, "README.home.md"), encoding="utf-8") as fh:
        rd = fh.read()
    rd = rd.replace("{{name}}", a.name).replace("{{org}}", a.org).replace("{{home}}", cal.get("home", a.org)).replace("{{base}}", base)
    with open(os.path.join(dest, "README.md"), "w", encoding="utf-8") as fh:
        fh.write(rd)
    if not os.path.isdir(os.path.join(dest, ".git")):
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=dest, check=True)
        subprocess.run(["sh", "scripts/install-hooks.sh"], cwd=dest, check=False, stdout=subprocess.DEVNULL)
    print(f"laid out {dest}\n  next: add events/YYYY/<date>-<words>.md, then  python3 -I tools/calgen.py check")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
