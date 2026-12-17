#!/bin/sh
# Lay a calendar for one home out of this template, in that home's tones, into ~/<org>/calendar.
#
#   sh scripts/new-calendar.sh <org> "<calendar name>" <tones file>
#   sh scripts/new-calendar.sh psychedelicsinrecovery "PIR® Calendar" tones/pir.toml
#
# The tones file holds the home's four shades from my-template's TONES.md and its porch's address and links
# (tones/ has one per home made so far). The new folder is a git repository with the fleet's hooks, and nothing on
# GitHub yet: scripts/create-on-github.sh is the line that makes <org>/calendar, and only Christopher runs it.
set -e
if [ $# -lt 3 ]; then
  echo "usage: sh scripts/new-calendar.sh <org> \"<calendar name>\" <tones file>" >&2
  exit 2
fi
here="$(cd "$(dirname "$0")/.." && pwd)"
python3 -I "$here/tools/stamp.py" "$1" "$2" "$3"
