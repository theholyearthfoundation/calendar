#!/usr/bin/env python3
"""Take a porch's own colour values, so the calendar wears what its home wears today.

  python3 -I scripts/follow-porch.py <file or https address> [--out theme/tones.css]

Reads either a Next.js porch's data file (src/data/site.ts, its `tone: { primary: "#…", … }` block) or a stylesheet
(every `--tone-*` custom property in it), and writes theme/tones.css with the same names: --tone-primary,
--tone-deep, --tone-mid, --tone-tint, --tone-on-dark, --tone-on-dark-soft. theme/theme.css mixes everything else
from those, as the porch does. Run by publish.yml before each build where the calendar follows its porch, so a
porch that changes its tones changes the calendar's at the next build. It writes only that one file.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import urllib.request

NAMES = {"primary": "primary", "deep": "deep", "mid": "mid", "tint": "tint", "onDark": "on-dark", "onDarkSoft": "on-dark-soft"}
HEX = r"#[0-9a-fA-F]{3,8}"


def read(src: str) -> str:
    if src.startswith("https://"):
        req = urllib.request.Request(src, headers={"User-Agent": "calendar-follow-porch/1.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8")
    with open(src, encoding="utf-8") as fh:
        return fh.read()


def tones_from(text: str) -> dict:
    found = {}
    block = re.search(r"\btone\s*:\s*\{(.*?)\}", text, re.S)
    if block:
        for k, v in re.findall(r"(\w+)\s*:\s*\"(" + HEX + r")\"", block.group(1)):
            if k in NAMES:
                found[NAMES[k]] = v
    if not found:
        for k, v in re.findall(r"--tone-([a-z-]+)\s*:\s*(" + HEX + r")", text):
            found.setdefault(k, v)
    return found


def main(argv) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("source")
    ap.add_argument("--out", default="theme/tones.css")
    a = ap.parse_args(argv)
    t = tones_from(read(a.source))
    need = ["primary", "deep", "mid", "tint"]
    missing = [k for k in need if k not in t]
    if missing:
        print(f"follow-porch: no {', '.join(missing)} found in {a.source}; theme/tones.css left as it is")
        return 1
    lines = ["/* The porch's own tones, taken by scripts/follow-porch.py from", f"   {a.source}", "   Do not edit by hand: run the script again. */", ":root {"]
    lines += [f"  --tone-{k}: {v};" for k, v in t.items()]
    lines.append("}")
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"follow-porch: {len(t)} tones written to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
