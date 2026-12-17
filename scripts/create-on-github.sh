#!/bin/sh
# Make a calendar live on GitHub: Christopher runs this, a helper never does.
#
#   sh scripts/create-on-github.sh --look <org>        says what it would do, and does nothing
#   sh scripts/create-on-github.sh <org>               creates <org>/calendar from ~/<org>/calendar
#   sh scripts/create-on-github.sh --combined [--look] creates drasticstatic/calendar from ~/code/calendar
#   sh scripts/create-on-github.sh --template [--look] creates drasticstatic/calendar-template, marked a template
#
# Each: creates the public repository, sets merge commits only (my-template's set-merge-methods.sh), sets its
# description, topics and website, pushes main, turns GitHub Pages on with GitHub Actions as its source, and runs
# publish.yml once more (the push's own run starts before Pages is on). An existing repository is left as it is.
set -e
look=0; mode=org; org=""
for a in "$@"; do
  case "$a" in
    --look) look=1 ;;
    --template) mode=template ;;
    --combined) mode=combined ;;
    -*) echo "unknown option $a" >&2; exit 2 ;;
    *) org="$a" ;;
  esac
done
merge="$HOME/code/my-template/scripts/set-merge-methods.sh"
case "$mode" in
  template)
    repo="drasticstatic/calendar-template"; dir="$HOME/code/calendar-template"; site=""
    desc="A calendar any home can host itself: one file per event, Google first, feeds for every other site."
    topics="calendar,template,icalendar,github-pages" ;;
  combined)
    repo="drasticstatic/calendar"; dir="$HOME/code/calendar"; site="https://drasticstatic.github.io/calendar/"
    desc="Every home's calendar in one view: each gathering marked with its home, linking to its own calendar."
    topics="calendar,community,events,github-pages" ;;
  *)
    [ -n "$org" ] || { echo "usage: sh scripts/create-on-github.sh [--look] <org> | --combined | --template" >&2; exit 2; }
    repo="$org/calendar"; dir="$HOME/$org/calendar"
    site="https://$(echo "$org" | tr '[:upper:]' '[:lower:]').github.io/calendar/"
    desc="Our calendar: gatherings in your own time zone, to follow in Google Calendar or any app."
    topics="calendar,events,icalendar,github-pages" ;;
esac
[ -d "$dir/.git" ] || { echo "no repository at $dir: lay it out first (scripts/new-calendar.sh)" >&2; exit 1; }
run() { if [ "$look" = 1 ]; then echo "  would run: $*"; else echo "+ $*"; "$@"; fi; }
echo "$repo from $dir"
if gh repo view "$repo" >/dev/null 2>&1; then
  echo "  $repo already exists on GitHub: nothing to create."
  exit 0
fi
run gh repo create "$repo" --public --source "$dir" --remote origin --description "$desc"
run sh "$merge" --fix "$repo"
if [ -n "$site" ]; then run gh repo edit "$repo" --homepage "$site"; fi
for t in $(echo "$topics" | tr ',' ' '); do run gh repo edit "$repo" --add-topic "$t"; done
run git -C "$dir" push -u origin main
if [ "$mode" = template ]; then
  run gh api -X PATCH "repos/$repo" -F is_template=true
else
  run gh api -X POST "repos/$repo/pages" -f build_type=workflow
  run gh workflow run publish.yml -R "$repo" --ref main
  echo "  then: $site once publish.yml has run (a minute or two)"
fi
