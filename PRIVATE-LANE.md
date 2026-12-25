# The private lane

*For meetings and events that are not open to everyone. This page comes with every calendar made from the template,
whether or not its home keeps a private lane.*

## In short

1. **The public calendar** shows a closed event only as its community publishes it itself: the name, the time, and that
   it is closed. It never shows a way in. An event the community does not publish is not there at all.
2. **The private lane** is a second repository, `calendar-private`, always private, beside the home's public `calendar`.
   It holds what the public one may not.
3. **Nothing is copied from one to the other.** There is no sync and no public twin, so nothing can leak through one.

## How a member gets a private event

GitHub Pages does not serve a private repository on the Free plan, and a calendar app cannot sign in to GitHub. So there
is **no page and no address to follow**. The tool writes files into `for-members/` instead: `calendar.ics` with every
private event, one `.ics` for each, and a plain list. Three ways to hand them on, the best first:

| Way | Who does it | Does it stay up to date? |
| --- | --- | --- |
| **A shared calendar.** Make a Google calendar for the group, share it with those people only, and import the `.ics` file | the group's own keeper | Yes, once the keeper changes it there too |
| **One file.** Send someone the `.ics` of the one event they belong to | the group's own keeper | No: a changed time needs a new file |
| **The repository.** A member who can read it on GitHub downloads the file | the member | No: download it again |

In Google, never tick "Make available to public" for that calendar, and never post its "secret address": anyone who has
that address can read everything in it.

## An event file here

The same file as on the public calendar (its fields are in that repository's `SCHEMA.md`), with these differences:

| Field | Needed | What it is |
| --- | --- | --- |
| `visibility` | yes | Always the one word `private`. |
| `uid` | yes | Begins with `private-`. The two marks go with the file, so a copy in the wrong place is recognised. |
| `who` | yes | Who the event is for, in the community's own words. |
| `public_uid` | when the community publishes the event | The `uid` of the same event on the public calendar. |
| `member_join_url` | no | A way in, given by the event's own keeper **for this purpose**. A link seen somewhere else is not enough. |
| `member_join_given_by` | with a link | Who gave it, by role ("the meeting's secretary"). Never a name. |
| `member_join_given_on` | with a link | The day it was given. |

- **With `public_uid`,** the name, times and summary are already public. The text below the front matter and the link are private.
- **Without it,** everything in the file is private, the event's existence included.
- A link also needs `member_links = true` in `calendar.toml`. `join_url` is refused here: an open meeting's link belongs on
  the public calendar.
- Email addresses, phone numbers, and passcodes outside a link are refused here too. **No check can recognise a person's
  name or a home address:** leave them out.

## What stops a leak

| Where | What it does |
| --- | --- |
| Every public calendar's `calgen.py check`, before each publish | Stops when any text file there, drafts and retired events included, bears a private mark |
| The same check, on join links | Refuses one on an event whose own words call it a closed, private or members-only meeting |
| The private lane's `calgen.py guard` | Reads the public calendar beside it, history included. Fails on a private uid, title, text or link found there, and never prints what it found |
| The private lane's `calgen.py check` | Refuses to run beside a workflow that publishes to Pages |
| Its pre-push hook | Asks GitHub whether the repository is private. Anything but yes, no push |
| Its `still-private` workflow | Fails when the repository is made public |

**What none of them can do:** stop a commit pushed to a public repository from being readable. The public check stops the
*page*, but the file is in the repository by then. Run the check before you push. They do not read pictures or PDFs, and
they do not know a private event retyped by hand in other words.

## If something slipped

1. If a way in got out, change the meeting's link or passcode first. That is the only step that closes the door.
2. Tell the home's keeper. Taking the file off the page is quick; taking it out of a public repository's history is a
   separate job, and copies others made stay.

## Starting one

From `calendar-template`: `python3 -I tools/private_lane.py <org> --page <the community's public meetings page>` lays it
out on this machine. The home's owner then runs `sh scripts/create-on-github.sh --private --look <org>`, and again
without `--look`. **A home with no closed meetings needs none of this.**
