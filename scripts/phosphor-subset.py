#!/usr/bin/env python3
"""Write the calendar's own cut-down copy of the Phosphor icon stylesheet: only the icons the arrival kit uses.

  python3 -I scripts/phosphor-subset.py <full style.css> <kit file.js> [<kit file.js> ...]

The full stylesheet is Phosphor regular's (@phosphor-icons/web 2.1.1, MIT), as Entheo Community's AstroLog keeps it
(changelog-astro/astro/public/assets/phosphor/style.css). The kit files are the homes' arrival/arrival.js and
arrival/org.js. Every quoted word and every ph-<name> in them that names a Phosphor icon is kept; nothing else is.
It writes tools/web/phosphor/style.css (the font file and its licence sit beside it) and lists the icons kept in
tools/web/phosphor/PROVENANCE.md. Run it again when a home's kit names a new icon.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
full = open(sys.argv[1], encoding="utf-8").read()
rules = dict(re.findall(r"^(\.ph\.ph-([a-z0-9-]+):before \{[^}]*\})", full, re.M) and
             [(m.group(2), m.group(1)) for m in re.finditer(r"^(\.ph\.ph-([a-z0-9-]+):before \{[^}]*\})", full, re.M)])
used = set()
for f in sys.argv[2:]:
    t = open(f, encoding="utf-8").read()
    used |= {q for q in re.findall(r"[\"']([a-z0-9][a-z0-9-]*)[\"']", t) if q in rules}
    used |= {q for q in re.findall(r"ph-([a-z0-9-]+)", t) if q in rules}
start = full.index("@font-face {")
base = full[start:full.index(".ph.ph-")]
base = re.sub(r'url\("\./Phosphor\.woff2"\) format\("woff2"\),\s*url\("\./Phosphor\.woff"\) format\("woff"\);',
              'url("./Phosphor.woff2") format("woff2");', base)
head = ("/* Phosphor Icons (regular), @phosphor-icons/web 2.1.1, MIT (LICENSE beside this file). A SUBSET: only the "
        f"{len(used)} icons the\n   homes' arrival kits name, made by scripts/phosphor-subset.py from the full stylesheet "
        "(PROVENANCE.md beside this file).\n   Served from the calendar's own address, never a CDN. The @font-face lists only "
        "the woff2 kept here. */\n")
out = head + base + "\n".join(rules[n] for n in sorted(used)) + "\n"
dest = os.path.join(ROOT, "tools", "web", "phosphor")
open(os.path.join(dest, "style.css"), "w", encoding="utf-8").write(out)
open(os.path.join(dest, "PROVENANCE.md"), "w", encoding="utf-8").write(
    "# The icon font\n\n"
    "`Phosphor.woff2` and `LICENSE`: Phosphor Icons (regular), @phosphor-icons/web 2.1.1, MIT, as Entheo Community's "
    "AstroLog keeps them (`changelog-astro/astro/public/assets/phosphor/`).\n\n"
    f"`style.css` is a **subset** of that package's stylesheet: the font face, the `.ph` rules, and the {len(used)} "
    "icons the homes' arrival kits name (ORG, PIR, Psanctuary, Psanctuary Church, THEF: every quoted word or "
    "`ph-<name>` in their `arrival/arrival.js` and `arrival/org.js` that is an icon), made by "
    "`scripts/phosphor-subset.py` on Dec 18, 2026. Icons not in the list draw nothing.\n\n"
    "Kept: " + ", ".join(f"`{n}`" for n in sorted(used)) + "\n")
print(f"{len(used)} of {len(rules)} icons kept")
