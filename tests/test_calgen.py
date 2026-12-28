"""The generator's own tests. Run: python3 -I -m unittest discover -s tests -v"""
import contextlib
import datetime as dt
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import calgen  # noqa: E402

NY = ZoneInfo("America/New_York")
CONFIG = """[calendar]
name = "Test calendar"
home = "Test home"
base_url = "https://test.github.io/calendar/"
default_timezone = "America/New_York"
id_domain = "test.github.io"
storage_prefix = "test-calendar-"
"""


def event(**kw):
    fm = {"uid": "test-event", "title": "Test event", "start": "2026-12-23T19:00", "end": "2026-12-23T20:30",
          "where": "online", "summary": "A test.", "source": "https://example.org/events", "source_read": "2026-12-17"}
    fm.update(kw)
    body = fm.pop("_body", "")
    return "---\n" + "".join(f"{k}: {v}\n" for k, v in fm.items() if v is not None) + "---\n" + body


class Calendar:
    """A throwaway calendar folder with the template's tools and theme."""

    def __init__(self, files):
        self.dir = tempfile.mkdtemp(prefix="calgen-test-")
        with open(os.path.join(self.dir, "calendar.toml"), "w") as fh:
            fh.write(CONFIG)
        shutil.copytree(os.path.join(ROOT, "theme"), os.path.join(self.dir, "theme"))
        for rel, text in files.items():
            p = os.path.join(self.dir, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as fh:
                fh.write(text)

    def __enter__(self):
        return self.dir

    def __exit__(self, *a):
        shutil.rmtree(self.dir, ignore_errors=True)


def build_errors(files):
    with Calendar(files) as d:
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                calgen.build(d, os.path.join(d, "dist"), dt.date(2026, 12, 17))
        except SystemExit as e:
            return str(e)
    return ""


class FrontMatter(unittest.TestCase):
    def test_lists_quotes_and_bools(self):
        fm, body = calgen.parse_front_matter('---\ntitle: "A: b"\ntags: [one, "two, three"]\nexample: true\nkeep:\n  - summary\n---\nHello\n', "x")
        self.assertEqual(fm["title"], "A: b")
        self.assertEqual(fm["tags"], ["one", "two, three"])
        self.assertIs(fm["example"], True)
        self.assertEqual(fm["keep"], ["summary"])
        self.assertEqual(body, "Hello\n")

    def test_no_front_matter(self):
        with self.assertRaises(calgen.EventError):
            calgen.parse_front_matter("title: x\n", "x")


class Validation(unittest.TestCase):
    def test_a_good_file_builds(self):
        self.assertEqual(build_errors({"events/2026/2026-12-23-test.md": event()}), "")

    def test_bad_files_fail_with_name_and_reason(self):
        # The refused things are put together from pieces, so this file itself holds no link, address or number.
        at, dot = chr(64), "."
        cases = {
            "end must be after start": event(end="2026-12-23T18:00"),
            "'summary' is required": event(summary=None),
            "unknown field 'colour'": event(colour="red"),
            "a join link": event(more_url="https://" + "zoom" + dot + "us/j/1"),
            "join details": event(summary="Pass" + "code 1234"),
            "an email address": event(summary="Write to " + "someone" + at + "example" + dot + "org"),
            "a phone number": event(summary="Call " + " ".join(["555", "0100", "200"])),
            "BYSETPOS is not supported": event(repeat="FREQ=MONTHLY;BYSETPOS=1"),
            "is not an IANA zone": event(timezone="Mars/Olympus"),
            "does not exist in America/New_York": event(start="2027-03-14T02:30", end="2027-03-14T03:30"),
        }
        for why, text in cases.items():
            name = "events/2026/2026-12-23-test.md"
            if "2027-03-14" in text:
                name = "events/2027/2027-03-14-test.md"
            err = build_errors({name: text})
            self.assertIn(name, err, why)
            self.assertIn(why, err)

    def test_keep_may_name_the_text_under_the_front_matter(self):
        # SCHEMA.md gives `[summary, body]` as the example, and the sync honours "body"; the check must agree.
        self.assertEqual(build_errors({"events/2026/2026-12-23-test.md": event(keep="[summary, body]")}), "")
        self.assertIn("keep must list field names", build_errors({"events/2026/2026-12-23-test.md": event(keep="[summary, nonsense]")}))

    def test_the_file_name_follows_the_start(self):
        self.assertIn("the file's date must be the start's date", build_errors({"events/2026/2026-12-24-test.md": event()}))
        self.assertIn("put the file in events/2026/", build_errors({"events/2027/2026-12-23-test.md": event()}))

    def test_uids_are_unique(self):
        err = build_errors({"events/2026/2026-12-23-a.md": event(), "events/2026/2026-12-23-b.md": event()})
        self.assertIn("is already used by", err)


class APublicMeetingsOwnLink(unittest.TestCase):
    '''The one exception (SCHEMA.md): in join_url, with its three fields, in a calendar that allows it. Nowhere else.'''

    # Put together from pieces, so this file itself holds no link. The meeting and its passcode are made up.
    ROOM = "https://" + "zoom" + ".us/j/" + "91234567890" + "?" + "pw" + "d=" + "MadeUp.1"
    NAME = "events/2026/2026-12-23-test.md"

    def good(self, **kw):
        fm = {"join_url": self.ROOM, "join_source": "https://example.org/community", "join_read": "2026-12-24", "open_to_public": "true"}
        fm.update(kw)
        return event(**fm)

    def errors(self, text, allowed=True):
        with Calendar({self.NAME: text}) as d:
            if allowed:
                with open(os.path.join(d, "calendar.toml"), "a") as fh:
                    fh.write("\n[privacy]\njoin_links = true\n")
            try:
                with contextlib.redirect_stdout(io.StringIO()) as buf:
                    code = calgen.check(d, os.path.join(d, "dist"), dt.date(2026, 12, 17))
            except SystemExit as e:
                return str(e)
            return buf.getvalue() if code else ""

    def test_a_public_meeting_with_its_source_passes(self):
        self.assertEqual(self.errors(self.good()), "")
        self.assertEqual(self.errors(self.good(repeat="FREQ=DAILY", _body="Every day.\n")), "")
        meet = "https://" + "meet.goo" + "gle.com/" + "abc-defg-hij"
        self.assertEqual(self.errors(self.good(join_url=meet)), "")

    def test_each_missing_or_wrong_piece_fails(self):
        zoom = "https://" + "zoom" + ".us/"
        cases = [
            ("join_url needs join_source", self.good(join_source=None)),
            ("join_url needs join_read", self.good(join_read=None)),
            ("join_url needs open_to_public: true", self.good(open_to_public=None)),
            ("join_url needs open_to_public: true", self.good(open_to_public="false")),
            ("only for an event with a join_url", self.good(join_url=None)),
            ("has not come yet", self.good(join_read="2999-01-01")),
            ("ticketing_url", self.good(ticketing_url="https://example.org/give")),
            ("members-only", self.good(tags="[online, members]")),
            ("Entheo Community", self.good(title="Weekly Assembly with Entheo Community")),
            ("Entheo Community", self.good(more_url="https://www.entheo.community/events")),
            ("a join link", self.good(join_source=self.ROOM)),
            ("a meeting's own room", self.good(join_url="https://example.org/room")),
            ("a meeting's own room", self.good(join_url="https://" + "t" + ".me/+madeup")),
            ("a meeting's own room", self.good(join_url=zoom + "meeting/register/madeup")),
            ("a meeting's own room", self.good(join_url=self.ROOM + "&uname=Someone")),
            ("a meeting's own room", self.good(join_url=self.ROOM.replace("https", "http"))),
        ]
        for why, text in cases:
            err = self.errors(text)
            self.assertIn(self.NAME, err, why)
            self.assertIn(why, err)

    def test_a_calendar_that_does_not_allow_it_refuses_it(self):
        self.assertIn("publishes no join link", self.errors(self.good(), allowed=False))

    def test_the_link_and_its_like_are_refused_everywhere_else(self):
        at, code = chr(64), "Pass" + "code 1234"
        for field in ("title", "where", "summary", "more_url", "source", "source_note", "_body"):
            self.assertIn("a join link", self.errors(self.good(**{field: self.ROOM})), field)
        for field in ("title", "where", "summary", "source_note", "_body"):
            self.assertIn("join details", self.errors(self.good(**{field: code})), field)
            self.assertIn("an email address", self.errors(self.good(**{field: "someone" + at + "example.org"})), field)
            self.assertIn("a phone number", self.errors(self.good(**{field: "Call " + " ".join(["555", "0100", "200"])})), field)
        self.assertIn("a join link", self.errors(self.good().replace("where: online", "where: online  # " + self.ROOM)))

    def test_the_built_files_may_hold_only_the_checked_link(self):
        with Calendar({self.NAME: self.good()}) as d:
            with open(os.path.join(d, "calendar.toml"), "a") as fh:
                fh.write("\n[privacy]\njoin_links = true\n")
            ev = calgen.load_events(d, calgen.load_config(d))
        self.assertNotIn("zoom", calgen.without_public_joins("<a href='" + self.ROOM + "'>", ev))
        other = self.ROOM.replace("91234567890", "99999999999")
        self.assertIn(other, calgen.without_public_joins(other, ev))
        self.assertIn(self.ROOM + "2", calgen.without_public_joins(self.ROOM + "2", ev))  # a longer link is another link

    def test_where_it_is_shown(self):
        with Calendar({self.NAME: self.good()}) as d:
            with open(os.path.join(d, "calendar.toml"), "a") as fh:
                fh.write("\n[privacy]\njoin_links = true\n")
            out = os.path.join(d, "dist")
            with contextlib.redirect_stdout(io.StringIO()):
                calgen.build(d, out, dt.date(2026, 12, 17))

            def read(*p):
                with open(os.path.join(out, *p), encoding="utf-8", newline="") as fh:
                    return fh.read()

            page, index, feed = read("e", "test-event", "index.html"), read("index.html"), json.loads(read("feeds", "events.json"))
            vevent = [c for c in calgen.read_ics(read("ics", "test-event.ics"))[0]["children"] if c["name"] == "VEVENT"][0]
        for html_text in (page, index):
            self.assertIn('href="' + self.ROOM + '"', html_text)
            self.assertIn('href="https://example.org/community"', html_text)
        self.assertIn("read 24 December 2026", page)
        self.assertEqual(calgen.prop(vevent, "URL")[1], self.ROOM)
        self.assertEqual(calgen.prop(vevent, "CONFERENCE")[1], self.ROOM)
        self.assertIn("https://example.org/community", calgen.ics_unescape(calgen.prop(vevent, "DESCRIPTION")[1]))
        self.assertEqual(calgen.prop(vevent, "DTSTAMP")[1], "20261224T000000Z")
        self.assertEqual([feed["events"][0][k] for k in ("join_url", "join_source", "join_read")],
                         [self.ROOM, "https://example.org/community", "2026-12-24"])

    def test_a_cancelled_meeting_shows_no_link(self):
        with Calendar({self.NAME: self.good(status="cancelled")}) as d:
            with open(os.path.join(d, "calendar.toml"), "a") as fh:
                fh.write("\n[privacy]\njoin_links = true\n")
            with contextlib.redirect_stdout(io.StringIO()):
                calgen.build(d, os.path.join(d, "dist"), dt.date(2026, 12, 17))
            with open(os.path.join(d, "dist", "calendar.ics")) as fh:
                self.assertNotIn("zoom", fh.read())

    def test_the_sync_keeps_the_link_with_its_file(self):
        sync = load_sync()
        sync.fetch = lambda url: FEED if url.endswith(".ics") else '<a href="https://example.org/circle.ics">iCal</a>'
        with Calendar({"sync.toml": '[[source]]\nname = "pub"\npage = "https://example.org/meetings/"\ncalendar = "Test Circle"\n'
                                    'uid_prefix = "t"\nwhere = "online"\nsummary = "A gathering."\n'}) as d:
            def run():
                with contextlib.redirect_stdout(io.StringIO()) as buf:
                    self.assertEqual(sync.main(["--root", d, "--write", "--today", "2026-12-17"]), 0)
                return buf.getvalue()

            run()
            p = os.path.join(d, "events", "2026", "2026-12-24-circle-s-winter-salon.md")
            with open(p, encoding="utf-8") as fh:
                fm, body = calgen.parse_front_matter(fh.read(), p)
            fm.update({"join_url": self.ROOM, "join_source": "https://example.org/meetings/", "join_read": "2026-12-24", "open_to_public": True})
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(sync.render_file(fm, body))
            self.assertIn("0 file(s) written", run())
            with open(p, encoding="utf-8") as fh:
                self.assertIn(self.ROOM, fh.read())


class ThePrivateLane(unittest.TestCase):
    '''PRIVATE-LANE.md: a private event never builds in a public calendar, and the lane finds its own words there.'''

    # Put together from pieces, so this file itself holds no link. The meeting and its passcode are made up.
    NUMBER, CODE = "9" + "8765432100", "MadeUp" + ".2"
    WAY_IN = "https://" + "zoom" + ".us/j/" + NUMBER + "?" + "pw" + "d=" + CODE
    NAME = "events/2026/2026-12-23-test.md"
    SECRET = "Bring the blue folder and come in by the side door this time."

    def private(self, **kw):
        fm = {"uid": "private-circle", "title": "The inner circle", "visibility": "private", "who": "the circle's own members",
              "summary": "The circle meets again.", "_body": self.SECRET + "\n"}
        fm.update(kw)
        return event(**fm)

    def with_link(self, **kw):
        return self.private(**({"member_join_url": self.WAY_IN, "member_join_given_by": "the circle's secretary",
                                "member_join_given_on": "2026-12-24"} | kw))

    @contextlib.contextmanager
    def lane(self, files, links=True):
        with Calendar(files) as d:
            with open(os.path.join(d, "calendar.toml"), "a") as fh:
                fh.write('\n[privacy]\nlane = "private"\n' + ("member_links = true\n" if links else ""))
            yield d

    def run_it(self, fn, *a):
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = fn(*a)
            return ("" if rc in (0, None) or isinstance(rc, dict) else buf.getvalue()), buf.getvalue()
        except SystemExit as e:
            return str(e), buf.getvalue()

    def public_error(self, files):
        with Calendar(files) as d:
            return self.run_it(calgen.check, d, os.path.join(d, "dist"), dt.date(2026, 12, 17))[0]

    def lane_error(self, text, links=True, extra=None):
        with self.lane({self.NAME: text} | (extra or {}), links) as d:
            return self.run_it(calgen.check, d, os.path.join(d, "for-members"), dt.date(2026, 12, 17))[0]

    def guard(self, private, public, before=None):
        '''The guard's answer, with the public calendar a git repository when `before` gives an earlier version.'''
        def git(d, *a):
            subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t", "-c", "core.hooksPath=/dev/null",
                            "-c", "commit.gpgsign=false", *a], check=True, capture_output=True)
        with self.lane({self.NAME: private}) as lane, Calendar(before or public) as pub:
            if before:
                git(pub, "init", "-q")
                git(pub, "add", "-A")
                git(pub, "commit", "-q", "-m", "one")
                for rel, text in ({r: "" for r in before} | public).items():
                    os.makedirs(os.path.dirname(os.path.join(pub, rel)), exist_ok=True)
                    with open(os.path.join(pub, rel), "w") as fh:
                        fh.write(text)
                git(pub, "add", "-A")
                git(pub, "commit", "-q", "-m", "two")
            return self.run_it(calgen.guard, lane, pub)

    def test_a_public_calendar_refuses_a_private_event(self):
        for text in (self.private(), self.with_link(), event(uid="private-circle"), event(who="members"),
                     event(visibility="private"), event(public_uid="other-event"), event(member_join_given_by="someone")):
            err = self.public_error({self.NAME: text})
            self.assertIn("private lane's event", err)
            self.assertIn(self.NAME, err)

    def test_a_draft_a_retired_event_and_a_copied_feed_are_refused_too(self):
        good = {self.NAME: event()}
        with self.lane({self.NAME: self.with_link()}) as d:
            self.run_it(calgen.build, d, os.path.join(d, "for-members"), dt.date(2026, 12, 17))
            with open(os.path.join(d, "for-members", "calendar.ics"), newline="") as fh:
                ics = fh.read()
            with open(os.path.join(d, "calendar.toml")) as fh:
                toml = fh.read()
        for rel, text in {"events/drafts/a.md": self.private(), "events/retired/a.md": self.private(), "notes.md": self.private(),
                          "assets/calendar.ics": ics, "old.toml": toml, "x.json": '{"events":[{"uid":"private-circle"}]}'}.items():
            err = self.public_error(good | {rel: text})
            self.assertIn(rel, err)
            self.assertIn("private lane's event", err)
        self.assertEqual(self.public_error(good), "")

    def test_a_message_never_repeats_the_way_in(self):
        for err in (self.public_error({self.NAME: self.with_link()}),
                    "".join(self.guard(self.with_link(), {self.NAME: event(), "notes.txt": self.WAY_IN + self.SECRET}))):
            self.assertTrue(err)
            for secret in (self.NUMBER, self.CODE, self.SECRET):
                self.assertNotIn(secret, err)

    def test_a_closed_meeting_never_carries_a_public_link(self):
        join = {"join_url": self.WAY_IN, "join_source": "https://example.org/community", "join_read": "2026-12-24", "open_to_public": "true"}
        for kw in ({"summary": "This is a closed meeting for some."}, {"title": "Private group"}, {"_body": "A members-only meeting.\n"}):
            with Calendar({self.NAME: event(**(join | kw))}) as d:
                with open(os.path.join(d, "calendar.toml"), "a") as fh:
                    fh.write("\n[privacy]\njoin_links = true\n")
                err = self.run_it(calgen.build, d, os.path.join(d, "dist"), dt.date(2026, 12, 17))[0]
            self.assertIn("call it closed, private or members-only", err)

    def test_the_lane_builds_files_for_members_and_no_page(self):
        with self.lane({self.NAME: self.with_link()}) as d:
            out = os.path.join(d, "for-members")
            self.assertEqual(self.run_it(calgen.check, d, out, dt.date(2026, 12, 17))[0], "")
            made = sorted(os.path.relpath(os.path.join(p, f), out) for p, _, fs in os.walk(out) for f in fs)
            self.assertEqual(made, ["README.md", "calendar.ics", "ics/private-circle.ics"])
            with open(os.path.join(out, "calendar.ics"), newline="") as fh:
                ics = fh.read().replace("\r\n ", "")
            self.assertIn("CLASS:PRIVATE", ics)
            self.assertIn("URL:" + self.WAY_IN, ics)
            with open(os.path.join(out, "README.md")) as fh:
                self.assertNotIn(self.NUMBER, fh.read())

    def test_the_lane_keeps_its_own_rules(self):
        self.assertEqual(self.lane_error(self.private()), "")
        self.assertEqual(self.lane_error(self.with_link()), "")
        for why, text in {
            "uid must begin": self.private(uid="circle"),
            "'visibility' is required": self.private(visibility=None),
            "must be private": self.private(visibility="public"),
            "'who' is required": self.private(who=None),
            "go together": self.with_link(member_join_given_by=None),
            "belongs on the public calendar": self.private(open_to_public="true"),
            "written by hand": self.private(sync="a-feed"),
            "a join link": self.private(_body="Come in: " + self.WAY_IN + "\n"),
            "never carry a join link": self.with_link(title="Entheo Community assembly"),
            "sends its own link": self.with_link(ticketing_url="https://example.org/give"),
        }.items():
            self.assertIn(why, self.lane_error(text), why)
        self.assertIn("holds no members' link", self.lane_error(self.with_link(), links=False))

    def test_the_lane_is_never_published(self):
        wf = {".github/workflows/publish.yml": "steps:\n  - uses: actions/deploy-pages@v4\n"}
        self.assertIn("never published", self.lane_error(self.private(), extra=wf))

    def test_the_guard_passes_what_the_community_publishes_itself(self):
        pub = {self.NAME: event(uid="circle", title="The inner circle", summary="This is a closed meeting.")}
        self.assertEqual(self.guard(self.with_link(public_uid="circle"), pub)[0], "")
        self.assertEqual(self.guard(self.with_link(), {self.NAME: event()})[0], "")
        self.assertIn("names no event", self.guard(self.with_link(public_uid="nobody"), pub)[0])

    def test_the_guard_finds_what_is_private(self):
        good = {self.NAME: event()}
        for why, extra in {
            "its link is in": {"notes.txt": "room " + self.NUMBER},
            "its link's passcode is in": {"notes.txt": "word " + self.CODE},
            "its text is in": {"notes.txt": "bring the BLUE folder, and come in by the side door this time"},
            "its title is in": {"events/drafts/x.md": "title: The inner circle\n"},
            "same title": {"events/2026/2026-12-23-b.md": event(uid="circle", title="The Inner Circle")},
        }.items():
            self.assertIn(why, self.guard(self.with_link(), good | extra)[0], why)

    def test_the_guard_reads_the_public_history(self):
        now = {self.NAME: event()}
        before = {"notes.txt": "room " + self.NUMBER + "\n"}
        self.assertIn("its link is in the public calendar's history", self.guard(self.with_link(), now, before)[0])
        self.assertEqual(self.guard(self.with_link(), now, {"notes.txt": "nothing here\n"})[0], "")


class Rules(unittest.TestCase):
    def starts(self, start, rule, until=dt.date(2027, 6, 1), excepts=()):
        r = calgen.parse_rrule(rule, "t")
        return [s for s in calgen.local_starts(start, r, until, NY) if s not in excepts]

    def test_weekly(self):
        s = self.starts(dt.datetime(2026, 12, 23, 19), "FREQ=WEEKLY;BYDAY=WE", dt.date(2027, 1, 14))
        self.assertEqual([x.day for x in s], [23, 30, 6, 13])

    def test_every_other_week(self):
        s = self.starts(dt.datetime(2026, 12, 9, 19), "FREQ=WEEKLY;INTERVAL=2;BYDAY=WE", dt.date(2027, 1, 31))
        self.assertEqual([x.date().isoformat() for x in s], ["2026-12-09", "2026-12-23", "2027-01-06", "2027-01-20"])

    def test_monthly_first_and_last(self):
        s = self.starts(dt.datetime(2027, 1, 1, 18), "FREQ=MONTHLY;BYDAY=1FR;COUNT=3")
        self.assertEqual([x.date().isoformat() for x in s], ["2027-01-01", "2027-02-05", "2027-03-05"])
        s = self.starts(dt.datetime(2026, 12, 27, 10), "FREQ=MONTHLY;BYDAY=-1SU", dt.date(2027, 3, 31))
        self.assertEqual([x.date().isoformat() for x in s], ["2026-12-27", "2027-01-31", "2027-02-28", "2027-03-28"])

    def test_until_in_utc(self):
        s = self.starts(dt.datetime(2026, 12, 2, 19, 30), "FREQ=WEEKLY;UNTIL=20261231T045959Z")
        self.assertEqual([x.day for x in s], [2, 9, 16, 23, 30])

    def test_daily_and_days_of_week(self):
        s = self.starts(dt.datetime(2026, 12, 18, 7, 55), "FREQ=WEEKLY;BYDAY=MO,WE,FR,SA", dt.date(2026, 12, 24))
        self.assertEqual([x.day for x in s], [18, 19, 21, 23])

    def test_occurrences_keep_wall_time_across_a_clock_change(self):
        with Calendar({"events/2027/2027-03-07-test.md": event(start="2027-03-07T10:00", end="2027-03-07T11:00",
                                                               repeat="FREQ=WEEKLY;BYDAY=SU")}) as d:
            cfg = calgen.load_config(d)
            ev = calgen.load_events(d, cfg)[0]
            occ = ev.occurrences(dt.datetime(2027, 3, 1, tzinfo=dt.timezone.utc), dt.datetime(2027, 3, 20, tzinfo=dt.timezone.utc))
            self.assertEqual([o[1].strftime("%d %H:%M") for o in occ], ["07 15:00", "14 14:00"])

    def test_except(self):
        with Calendar({"events/2026/2026-12-23-test.md": event(repeat="FREQ=WEEKLY;BYDAY=WE", **{"except": "[2026-12-30T19:00]"})}) as d:
            cfg = calgen.load_config(d)
            ev = calgen.load_events(d, cfg)[0]
            occ = ev.occurrences(dt.datetime(2026, 12, 20, tzinfo=dt.timezone.utc), dt.datetime(2027, 1, 10, tzinfo=dt.timezone.utc))
            self.assertEqual([o[0].day for o in occ], [23, 6])


class ICalendar(unittest.TestCase):
    def test_fold_never_splits_a_character(self):
        line = "SUMMARY:" + "🌵" * 40
        folded = calgen.ics_fold(line)
        for part in folded.split("\r\n"):
            self.assertLessEqual(len(part.encode("utf-8")), 75)
        self.assertEqual(folded.replace("\r\n ", ""), line)

    def test_escape_round_trip(self):
        s = 'One, two; three\\four\nfive'
        self.assertEqual(calgen.ics_unescape(calgen.ics_escape(s)), s)

    def test_new_york_zone(self):
        lines = calgen.vtimezone("America/New_York", 2025, 2028)
        self.assertIn("RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU", lines)
        self.assertIn("RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU", lines)
        self.assertIn("TZOFFSETTO:-0400", lines)

    def test_a_zone_without_daylight_time(self):
        lines = calgen.vtimezone("Atlantic/Reykjavik", 2025, 2028)
        self.assertIn("TZOFFSETTO:+0000", lines)
        self.assertNotIn("BEGIN:DAYLIGHT", lines)

    def test_build_check_and_compare(self):
        files = {
            "events/2026/2026-12-23-weekly.md": event(repeat="FREQ=WEEKLY;BYDAY=WE", tags="[online, weekly]",
                                                       _body="Longer **words**, with a [link](https://example.org/).\n"),
            "events/2027/2027-02-26-weekend.md": event(uid="weekend", start="2027-02-26", end="2027-02-28", where='"St. Augustine, FL"'),
            "events/2027/2027-01-01-london.md": event(uid="london", start="2027-01-01T18:30", end="2027-01-01T20:00",
                                                       timezone="Europe/London", repeat="FREQ=MONTHLY;BYDAY=1FR;COUNT=6"),
        }
        with Calendar(files) as d:
            out = os.path.join(d, "dist")
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(calgen.check(d, out, dt.date(2026, 12, 17)), 0, buf.getvalue())
            with open(os.path.join(out, "feeds", "events.json")) as fh:
                doc = json.load(fh)
            self.assertEqual(doc["version"], calgen.FEED_VERSION)
            self.assertEqual({e["uid"] for e in doc["events"]}, {"test-event", "weekend", "london"})
            for f in ("index.html", "calendar.ics", "feeds/rss.xml", ".nojekyll", "e/weekend/index.html", "ics/london.ics"):
                self.assertTrue(os.path.exists(os.path.join(out, f)), f)
            with open(os.path.join(out, "calendar.ics"), "rb") as fh:
                raw = fh.read()
            self.assertEqual(calgen.validate_ics_bytes(raw, "calendar.ics"), [])
            self.assertIn(b"DTEND;VALUE=DATE:20270301", raw)
            with open(os.path.join(out, "index.html")) as fh:
                page = fh.read()
            # Nothing is fetched from another address: no outside script, picture, frame or stylesheet.
            self.assertNotRegex(page, r'<(script|img|iframe|source|video|audio)[^>]+src="(https?:)?//')
            import re
            for tag in re.findall(r"<link [^>]+>", page):
                if re.search(r'rel="(stylesheet|icon|preload|preconnect|modulepreload)"', tag):
                    self.assertNotRegex(tag, r'href="(https?:)?//', tag)

    def test_the_validator_catches_a_long_line(self):
        bad = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\nX-LONG:" + b"a" * 80 + b"\r\nEND:VCALENDAR\r\n"
        self.assertTrue(any("octets" in p for p in calgen.validate_ics_bytes(bad, "x")))


def load_sync():
    import importlib.util
    spec = importlib.util.spec_from_file_location("sync_under_test", os.path.join(ROOT, "scripts", "sync.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# A made-up published calendar: every title and name here is invented for the test.
FEED = "\r\n".join([
    "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:test", "X-WR-CALNAME:Test Circle", "X-WR-TIMEZONE:America/New_York",
    *[line for i, (title, rule) in enumerate([
        ("Circle's Winter Salon", "FREQ=WEEKLY;BYDAY=TH"),
        ("Consultation between Avery Quill and Tobin Marsh", None),
        ("Introduction call", None),
        ("Circle's 1:1 with Avery Quill", None),
        ("Circle's private planning", None),
        ("Another Community's Night Meeting", "FREQ=WEEKLY;BYDAY=FR"),
        ("Coffee with Tobin", None),
    ]) for line in ["BEGIN:VEVENT", f"UID:test-{i}", "DTSTAMP:20261201T000000Z",
                    "DTSTART;TZID=America/New_York:20261224T190000", "DTEND;TZID=America/New_York:20261224T200000",
                    f"SUMMARY:{title}", "DESCRIPTION:Not copied from a local feed.", *([f"RRULE:{rule}"] if rule else []),
                    "END:VEVENT"]],
    "END:VCALENDAR", ""])


class SyncRules(unittest.TestCase):
    def test_a_local_feed_comes_across_only_through_its_allowlist(self):
        sync = load_sync()
        cal = calgen.read_ics(FEED)[0]
        src = {"name": "test-local", "feed": "made-up", "local_only": True, "uid_prefix": "test", "source_text": "The circle's own published calendar",
               "only": ["^Circle'?s "], "never": ["(?i)private"], "where": "online", "style": "plain",
               "summary": "One of the circle's gatherings."}
        cfg = {"default_timezone": "America/New_York"}
        out, held = sync.events_from(src, cal, cfg, dt.date(2026, 12, 17), dt.date(2026, 12, 17))
        self.assertEqual([fm["title"] for fm, _ in out], ["Circle's Winter Salon"])
        fm, body = out[0]
        self.assertEqual(fm["source"], "The circle's own published calendar")
        self.assertNotIn("source_note", {k for k, v in fm.items() if v})
        self.assertEqual(body, "")  # a local feed's descriptions are not copied
        reasons = sorted(why for _, why in held)
        self.assertEqual(reasons.count(sync.HELD_MEETING), 4)  # between, introduction, 1:1, "with" a name
        self.assertEqual(reasons.count(sync.HELD_NEVER), 1)
        self.assertEqual(reasons.count(sync.HELD_ONLY), 1)

    def test_an_address_for_a_public_source_keeps_its_citation(self):
        with Calendar({}) as d:
            with open(os.path.join(d, "sync.toml"), "w") as fh:
                fh.write('[[source]]\nname = "pub"\npage = "https://example.org/meetings/"\ncalendar = "Test Circle"\nuid_prefix = "t"\n')
            with open(os.path.join(d, "sync.local.toml"), "w") as fh:
                fh.write('[[source]]\nname = "pub"\nfeed = "made-up"\nonly = ["x"]\n')
            with self.assertRaises(SystemExit) as e, contextlib.redirect_stdout(io.StringIO()):
                load_sync().main(["--root", d])
            self.assertIn("give only its feed", str(e.exception))
            self.assertNotIn("made-up", str(e.exception))

    def test_apple_rules_are_read(self):
        sync = load_sync()
        self.assertEqual(sync.normalize_rrule("FREQ=MONTHLY;BYDAY=SU;BYSETPOS=1"), "FREQ=MONTHLY;BYDAY=1SU")
        self.assertEqual(sync.normalize_rrule("FREQ=MONTHLY;UNTIL=20261207T045959Z;BYDAY=SU;BYSETPOS=-1"),
                         "FREQ=MONTHLY;UNTIL=20261207T045959Z;BYDAY=-1SU")
        self.assertEqual(sync.normalize_rrule("FREQ=WEEKLY;INTERVAL=4;BYDAY=1TU"), "FREQ=WEEKLY;INTERVAL=4;BYDAY=TU")
        calgen.parse_rrule(sync.normalize_rrule("FREQ=MONTHLY;BYDAY=TU;BYSETPOS=2"), "t")

    def test_a_local_source_without_its_lists_is_refused(self):
        with Calendar({}) as d:
            local = os.path.join(d, "sync.local.toml")
            with open(local, "w") as fh:
                fh.write('[[source]]\nname = "x"\nfeed = "made-up"\nuid_prefix = "x"\nsource_text = "A calendar"\nonly = ["^X"]\n')
            with self.assertRaises(SystemExit) as e, contextlib.redirect_stdout(io.StringIO()):
                load_sync().main(["--root", d])
            self.assertIn("never", str(e.exception))
            self.assertNotIn("made-up", str(e.exception))


class WearingTheHome(unittest.TestCase):
    def test_kit_mode_google_first_and_neighbours(self):
        files = {"events/2026/2026-12-23-test.md": event()}
        with Calendar(files) as d:
            with open(os.path.join(d, "calendar.toml"), "a") as fh:
                fh.write('\n[site]\nmode = "kit"\nname = "A home\'s calendar"\n\n[[neighbours]]\nname = "Next door"\nurl = "https://example.org/calendar/"\n')
            with contextlib.redirect_stdout(io.StringIO()):
                calgen.build(d, os.path.join(d, "dist"), dt.date(2026, 12, 17))
            with open(os.path.join(d, "dist", "index.html")) as fh:
                page = fh.read()
            self.assertIn('data-arrival-site="calendar"', page)
            self.assertIn("window.ARRIVAL_SITE", page)
            self.assertNotIn("prefers-color-scheme: light", page)  # the kit sets the light, not this page
            order = [page.index(w) for w in ("Google Calendar.", "Apple Calendar.", "Outlook.", "Any other app")]
            self.assertEqual(order, sorted(order))
            self.assertIn("not only on Apple devices", page)
            self.assertIn("adds just that one gathering", page)
            self.assertIn('href="https://example.org/calendar/"', page)
            with open(os.path.join(d, "dist", "e", "test-event", "index.html")) as fh:
                ev = fh.read()
            self.assertLess(ev.index("Add to Google Calendar"), ev.index(".ics)"))


class FindingAGathering(unittest.TestCase):
    def test_the_search_field_is_on_the_board_and_hidden_without_javascript(self):
        files = {"events/2026/2026-12-23-test.md": event(tags="[walk]")}
        with Calendar(files) as d:
            with contextlib.redirect_stdout(io.StringIO()):
                calgen.build(d, os.path.join(d, "dist"), dt.date(2026, 12, 17))
            with open(os.path.join(d, "dist", "index.html")) as fh:
                page = fh.read()
            with open(os.path.join(d, "dist", "e", "test-event", "index.html")) as fh:
                ev = fh.read()
        self.assertIn('<div class="cal-find" role="search" hidden>', page)  # without JavaScript the whole list shows
        self.assertIn('<label class="cal-find-label" for="cal-find">Find a gathering</label>', page)
        self.assertIn('id="cal-find-count" role="status" aria-live="polite"', page)
        self.assertLess(page.index('class="cal-find"'), page.index('id="cal-list"'))
        self.assertNotIn('class="cal-find"', ev)  # an event's own page has nothing to search


class Payload(unittest.TestCase):
    def test_only_a_change_in_the_events_counts(self):
        a = {"calendar": {}, "events": [{"uid": "a", "title": "A", "next": [], "generated": 1}]}
        b = json.loads(json.dumps(a))
        b["generated"] = "later"
        with tempfile.TemporaryDirectory() as d:
            pa, pb = os.path.join(d, "a.json"), os.path.join(d, "b.json")
            json.dump(a, open(pa, "w"))
            json.dump(b, open(pb, "w"))
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(calgen.payload(pa, pb), 3)
            b["events"][0]["title"] = "A, moved"
            b["events"].append({"uid": "b", "title": "B", "next": []})
            json.dump(b, open(pb, "w"))
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(calgen.payload(pa, pb), 0)
            sent = json.loads(buf.getvalue())
            self.assertEqual([e["uid"] for e in sent["added"]], ["b"])
            self.assertEqual([e["uid"] for e in sent["changed"]], ["a"])


if __name__ == "__main__":
    unittest.main()
