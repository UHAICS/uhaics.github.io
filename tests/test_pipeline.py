import json
from aggregator._compat import tomllib
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from aggregator import output, speakers
from aggregator.classify import classify, detect_kind, rule_score
from aggregator.model import TZ, Event
from aggregator.pipeline import dedupe, run
from aggregator.sources import bauer_disc, cullen, ece_speakers, ics, moderncampus, pages
from aggregator.sources._util import parse_date, parse_times

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).parent / "fixtures"
CONFIG = tomllib.loads((ROOT / "config.toml").read_text())
CCFG = CONFIG["classifier"]
MC_CFG = next(s for s in CONFIG["source"] if s["type"] == "moderncampus")


def ev(title, unit="UH - University of Houston", desc="", **kw):
    return Event(uid=title, title=title, start=datetime(2027, 1, 20, 11, tzinfo=TZ), url="",
                 source="test", unit=unit, description=desc, **kw)


class ModernCampusTest(unittest.TestCase):
    def setUp(self):
        self.events = moderncampus.parse(json.loads((FIX / "moderncampus_events.json").read_text()), MC_CFG)

    def test_times_are_converted_from_utc_to_houston(self):
        sem = next(e for e in self.events if "Formal Verification" in e.title)
        # Listed on the CS seminars page as Friday, December 4, 2026, 11 AM.
        self.assertEqual(sem.start, datetime(2026, 12, 4, 11, 0, tzinfo=TZ))
        self.assertFalse(sem.all_day)
        self.assertTrue(sem.url.startswith("https://www.uh.edu/nsm/computer-science/"))

    def test_all_day_events(self):
        games = next(e for e in self.events if e.title == "Centennial Games")
        self.assertTrue(games.all_day)
        self.assertEqual(games.start.date().isoformat(), "2026-10-09")

    def test_excluded_categories_are_dropped(self):
        items = [{"id": "x", "title": "Game", "categoryName": "Athletics", "startDatetime": "2027-01-01T18:00"}]
        self.assertEqual(moderncampus.parse(items, MC_CFG), [])


class CullenTest(unittest.TestCase):
    def test_parse_table(self):
        events = cullen.parse((FIX / "cullen_events.html").read_text(), {"name": "cullen", "url": "u"})
        self.assertEqual(len(events), 5)  # 6 <tr>, one is the header row
        mae = next(e for e in events if e.title.startswith("[MAE]"))
        self.assertEqual(mae.unit, "Cullen - MAE")
        self.assertEqual(mae.start.utcoffset(), timedelta(hours=-6))
        self.assertTrue(all(e.url.startswith("http") for e in events))


class EceSpeakersTest(unittest.TestCase):
    def test_parse_local_times_and_cutoff(self):
        page = (FIX / "ece_speaker_series.html").read_text()
        cfg = {"name": "ece", "url": "u", "days_back": 120}
        events = ece_speakers.parse(page, cfg, now=datetime(2026, 12, 15, tzinfo=TZ))
        self.assertEqual(len(events), 3)  # the 2014-era entry is cut off
        wu = events[0]
        self.assertIn("Deep Learning Meets Cryptography", wu.title)
        # The page marks 11:15 with "Z", but it is local time.
        self.assertEqual(wu.start, datetime(2026, 11, 20, 11, 15, tzinfo=TZ))
        self.assertIn("Hongyi", wu.description)
        self.assertTrue(wu.url.startswith("https://www.ece.uh.edu/"))
        self.assertEqual(wu.kind, "seminar")


class BauerDiscTest(unittest.TestCase):
    def setUp(self):
        page = (FIX / "bauer_disc_seminars.html").read_text()
        self.events = {e.description.split("Speaker: ")[1].split(",")[0].split(" Assoc")[0]: e
                       for e in bauer_disc.parse(page, {"name": "disc", "url": "u"})}

    def test_topic_time_room_and_abstract(self):
        hu = self.events["Ming Hu"]
        self.assertEqual(hu.title, "AI × OM: Decode, Distill, Design, Discover")
        self.assertEqual(hu.start, datetime(2027, 3, 5, 10, 30, tzinfo=TZ))
        self.assertEqual(hu.end, datetime(2027, 3, 5, 12, 0, tzinfo=TZ))
        self.assertEqual(hu.location, "Melcher Hall 118")
        self.assertIn("operations management", hu.description)

    def test_missing_topic_uses_speaker(self):
        self.assertEqual(self.events["Liwei Chen"].title, "DISC Research Seminar: Liwei Chen")

    def test_room_written_backwards(self):
        self.assertEqual(self.events["Sunil Wattal"].location, "Melcher Hall 116")


class UtilTest(unittest.TestCase):
    def test_dates(self):
        from datetime import date
        self.assertEqual(parse_date("Friday December 4, 2026 11 AM"), date(2026, 12, 4))
        self.assertEqual(parse_date("Sep 11 2026"), date(2026, 9, 11))
        self.assertEqual(parse_date("04/06/27"), date(2027, 4, 6))
        self.assertEqual(parse_date("October 7", 2026), date(2026, 10, 7))
        # "Friday January 22, 2026" is a Thursday; the Friday is in 2027.
        self.assertEqual(parse_date("Friday January 22, 2026"), date(2027, 1, 22))

    def test_times(self):
        self.assertEqual(parse_times("11 AM"), ((11, 0), None))
        self.assertEqual(parse_times("12:00PM – 1:00PM"), ((12, 0), (13, 0)))
        self.assertEqual(parse_times("4-5 PM"), ((16, 0), (17, 0)))
        self.assertEqual(parse_times("11:00 - 12:00 PM"), ((11, 0), (12, 0)))
        self.assertEqual(parse_times("10:30-12:00"), ((10, 30), (12, 0)))
        self.assertEqual(parse_times("Tuesdays at 2:30 PM"), ((14, 30), None))


class PagesTest(unittest.TestCase):
    def cfg(self, **kw):
        return {"name": "t", "url": "https://www.uh.edu/x/", **kw}

    def test_cs_seminars(self):
        evs = pages.parse_cs_seminars((FIX / "cs_seminars.html").read_text(), self.cfg())
        by = {e.start.date().isoformat(): e for e in evs}
        hc = by["2026-10-16"]
        self.assertTrue(hc.title.endswith("From Community Needs to System Development"))  # wrapped title
        self.assertIn("Chorong Park", hc.description)
        self.assertEqual(hc.location, "PGH 232")
        self.assertEqual(hc.start.hour, 11)
        self.assertEqual(by["2027-01-22"].title, "Computer Science Distinguished Seminar: Jian Pei")

    def test_math_colloquium_uses_abstract_link_date(self):
        evs = pages.parse_math_colloquium((FIX / "math_colloquium.html").read_text(),
                                          self.cfg(default_time="3:00 PM - 4:00 PM"))
        self.assertEqual(evs[0].start, datetime(2026, 10, 7, 15, tzinfo=TZ))
        self.assertIn("Mars Sample Return", evs[0].title)
        self.assertTrue(evs[0].url.endswith("talk.php?file=2026.10.07.php"))

    def test_des_seminar(self):
        evs = pages.parse_des_seminar((FIX / "des_seminar.html").read_text(), self.cfg())
        titles = [e.title for e in evs]
        self.assertIn("FSU Math and AI panel", titles)
        self.assertNotIn("TBD", titles)  # placeholder talk skipped
        panel = evs[titles.index("FSU Math and AI panel")]
        self.assertEqual((panel.start.hour, panel.start.minute), (12, 20))

    def test_physics_skips_open_slots(self):
        evs = pages.parse_physics_colloquium((FIX / "physics_colloquium.html").read_text(),
                                             self.cfg(default_time="2:30 PM - 3:30 PM"))
        self.assertEqual([e.title for e in evs], ["Using Nuclear Reactors to Study Neutrino Oscillations"])
        self.assertEqual(evs[0].start, datetime(2027, 4, 6, 14, 30, tzinfo=TZ))

    def test_stats_seminar(self):
        evs = pages.parse_stats_seminar((FIX / "stats_seminar.html").read_text(),
                                        self.cfg(default_time="2:00 PM - 3:00 PM"))
        by = {e.start.date().isoformat(): e for e in evs}
        self.assertIn("Tensors", by["2026-09-25"].title)
        self.assertEqual(by["2026-09-25"].start.hour, 14)
        self.assertEqual(by["2026-10-07"].start.hour, 16)  # "Time: 4-5 PM" overrides the default
        self.assertEqual(by["2026-11-12"].start.hour, 11)  # "11:00 - 12:00 PM"
        self.assertIn("Debangan Dey", by["2026-11-12"].description)

    def test_ics(self):
        evs = ics.parse((FIX / "economics.ics").read_text(), self.cfg())
        self.assertEqual(evs[0].title, "Lorenzo Caliendo, Yale-UH Macro Workshop")
        self.assertEqual(evs[0].start, datetime(2022, 9, 26, 16, tzinfo=TZ))  # 21:00Z = 4 PM CDT


class MorePagesTest(unittest.TestCase):
    def cfg(self, **kw):
        return {"name": "t", "url": "https://www.me.uh.edu/research/seminars", **kw}

    def test_cullen_dept_tbd_titles_use_speaker(self):
        evs = pages.parse_cullen_dept((FIX / "cullen_dept_me.html").read_text(), self.cfg(series="ME Seminar"))
        titles = {e.start.date().isoformat(): e.title for e in evs}
        self.assertEqual(titles["2027-01-21"], "ME Seminar: Gregory Jackson")
        self.assertEqual(titles["2027-02-11"], "An Engineering Approach to Modeling Wildland Fire")
        self.assertEqual(evs[0].start.hour, 14)

    def test_table_without_year_and_wrapped_title(self):
        evs = pages.parse_seminar_table((FIX / "biology_table.html").read_text(),
                                        self.cfg(default_time="10:00 AM - 11:00 AM"))
        by = {e.start.date().isoformat(): e for e in evs}
        self.assertEqual(by["2026-09-09"].start.hour, 10)
        self.assertEqual(by["2026-09-30"].title, "Structure, function and evolution of viral nuclease-resistant RNAs")
        self.assertLess(rule_score(by["2026-09-09"], CCFG)[0], 0.5)  # "RNA programming" is not software

    def test_table_columns(self):
        evs = pages.parse_seminar_table((FIX / "eas_table.html").read_text(), self.cfg(
            series="EAS Seminar", columns=["date", "speaker", "affiliation", "title", "format", "host"]))
        by = {e.start.date().isoformat(): e for e in evs}
        self.assertEqual(by["2026-09-04"].title, "City Digital Twins")
        self.assertIn("UT Austin", by["2026-09-04"].description)
        self.assertEqual(by["2026-08-28"].title, "EAS Seminar: EAS Faculty Lightning Talks")  # title "N/A"

    def test_ist_uses_displayed_time(self):
        evs = ece_speakers.parse((FIX / "ist_seminars.html").read_text(),
                                 {"name": "ist", "url": "https://www.ist.uh.edu/research/seminars"})
        self.assertEqual(evs[0].start, datetime(2026, 4, 27, 10, 30, tzinfo=TZ))  # attribute says 15:30Z
        self.assertTrue(evs[0].url.startswith("https://www.ist.uh.edu/"))

    def test_dated_text(self):
        evs = pages.parse_dated_text((FIX / "lyceum.html").read_text(), self.cfg(default_time="1:00 PM - 2:00 PM"))
        self.assertEqual(evs[0].title, "The Declaration as Foundation for the Constitution")
        self.assertEqual(evs[0].start, datetime(2026, 9, 18, 13, tzinfo=TZ))
        self.assertIn("Steven Skultety", evs[0].description)
        eti = pages.parse_dated_text((FIX / "eti.html").read_text(), self.cfg(start_marker="Upcoming Seminars"))
        self.assertEqual([e.title for e in eti][:1], ["AI, Energy, and Data Centers"])
        self.assertEqual(eti[0].start.date().isoformat(), "2025-11-17")

    def test_foresight_ranges(self):
        evs = pages.parse_foresight((FIX / "foresight.html").read_text(), self.cfg())
        first = evs[0]
        self.assertEqual((first.start.date().isoformat(), first.end.date().isoformat()), ("2026-10-06", "2026-11-03"))
        self.assertTrue(first.all_day)


class ClassifyTest(unittest.TestCase):
    def test_ai_title_is_kept(self):
        self.assertGreaterEqual(rule_score(ev("Vision-Language Models for Robotics"), CCFG)[0], 0.5)

    def test_cased_ai_does_not_match_inside_words(self):
        self.assertLess(rule_score(ev("Painting with Air: Spring Mailing Fair"), CCFG)[0], 0.5)
        self.assertGreaterEqual(rule_score(ev("Ethics of AI in Hiring"), CCFG)[0], 0.5)

    def test_trusted_unit_is_kept_unless_excluded(self):
        self.assertGreaterEqual(rule_score(ev("Lunch with the Chair", unit="NSM - CS"), CCFG)[0], 0.5)
        self.assertEqual(rule_score(ev("NSM Commencement / Graduation", unit="NSM - CS"), CCFG)[0], 0)

    def test_it_acronym(self):
        self.assertGreaterEqual(rule_score(ev("The Threshold Effect of IT Complexity"), CCFG)[0], 0.5)
        self.assertLess(rule_score(ev("WHAT IS IT LIKE TO STUDY ABROAD"), CCFG)[0], 0.5)

    def test_unrelated_event_is_dropped(self):
        self.assertEqual(rule_score(ev("Coffee With A Cop"), CCFG)[0], 0)

    def test_description_only_signal_is_borderline(self):
        s, _ = rule_score(ev("Lunch & Learn", desc="We will discuss machine learning in practice."), CCFG)
        self.assertTrue(CCFG["llm_lower_bound"] <= s < CCFG["include_threshold"])

    def test_review_units_reach_the_llm(self):
        class FakeLLM:
            def __init__(self):
                self.seen = []

            def judge(self, e):
                self.seen.append(e.title)
                return {"relevant": True, "topics": ["Data Science"], "reason": "fake"}

        llm = FakeLLM()
        kept = classify([ev("Undergraduate Research Day", unit="Honors - OURMA")], CCFG, llm)
        self.assertEqual(llm.seen, ["Undergraduate Research Day"])
        self.assertEqual(kept[0].topics, ["Data Science"])

    def test_llm_gives_up_after_repeated_failures(self):
        import tempfile

        from unittest import mock

        from aggregator.classify import LLMClassifier

        with tempfile.TemporaryDirectory() as d:
            llm = LLMClassifier({"base_url": "http://x/v1", "model": "m"}, Path(d) / "c.json")
            with mock.patch("aggregator.classify.post_json", side_effect=TimeoutError("timed out")) as post, \
                    self.assertLogs("aggregator.classify", "WARNING"):
                for i in range(10):
                    self.assertIsNone(llm.judge(ev(f"Borderline talk {i}")))
            self.assertEqual(post.call_count, 3)
            self.assertTrue(llm.down)

    def test_bad_replies_do_not_trip_the_breaker(self):
        import tempfile

        from unittest import mock

        from aggregator.classify import LLMClassifier

        reply = {"choices": [{"message": {"content": "Sure! It is relevant."}}]}
        with tempfile.TemporaryDirectory() as d:
            llm = LLMClassifier({"base_url": "http://x/v1", "model": "m"}, Path(d) / "c.json")
            with mock.patch("aggregator.classify.post_json", return_value=reply) as post, \
                    self.assertLogs("aggregator.classify", "WARNING"):
                for i in range(5):
                    llm.judge(ev(f"Borderline talk {i}"))
            self.assertEqual(post.call_count, 5)
            self.assertFalse(llm.down)

    def test_kinds(self):
        self.assertEqual(detect_kind("[Proposal Defense] Something"), "defense")
        self.assertEqual(detect_kind("Computer Science Distinguished Seminar"), "seminar")
        self.assertEqual(detect_kind("ICPC South Central - Regional Contest"), "competition")


class SpeakerTest(unittest.TestCase):
    def assign(self, e, llm=None):
        speakers.assign([e], llm)
        return e.speaker, e.affiliation

    def test_labelled_speaker_is_split_and_cleaned(self):
        e = ev("Seminar", speaker="Dr. Aaron Higuera, Rice University", kind="seminar")
        self.assertEqual(self.assign(e), ("Aaron Higuera", "Rice University"))
        e = ev("Seminar", speaker="Gopal Pandurangan, Department of Computer Science, University of Houston")
        self.assertEqual(self.assign(e), ("Gopal Pandurangan", "University of Houston"))

    def test_job_titles_are_dropped_from_affiliation(self):
        e = ev("S", speaker="Tinglong Dai",
               affiliation="Bernard T. Ferrari Professor at the Johns Hopkins Carey Business School")
        self.assertEqual(self.assign(e), ("Tinglong Dai", "Johns Hopkins Carey Business School"))
        e = ev("S", speaker="Huigang Liang", affiliation="Professor of MIS, University of Memphis")
        self.assertEqual(self.assign(e), ("Huigang Liang", "University of Memphis"))
        e = ev("S", speaker="Robbe Goris, Associate Professor, Department of Psychology, "
                            "The University of Texas at Austin")
        self.assertEqual(self.assign(e), ("Robbe Goris", "The University of Texas at Austin"))
        e = ev("S", speaker="Liwei Chen", affiliation="Associate Professor of the Operations, Business Analytics, "
                                                    "and Information Systems at the University of Cincinnati")
        self.assertEqual(self.assign(e), ("Liwei Chen", "University of Cincinnati"))

    def test_slash_separates_affiliation(self):
        self.assertEqual(self.assign(ev("S", speaker="Dr. Xiangdong Lyu/UT Health")), ("Xiangdong Lyu", "UT Health"))
        self.assertEqual(self.assign(ev("S", speaker="Feng's Lab")), ("", ""))

    def test_panel_stays_whole(self):
        e = ev("Panel", speaker="Ettore Aldrovandi, Jeremy Avigad and Alex Kontorovich")
        self.assertEqual(self.assign(e)[0], "Ettore Aldrovandi, Jeremy Avigad and Alex Kontorovich")

    def test_bauer_cell_without_bold(self):
        page = (FIX / "bauer_disc_seminars.html").read_text()
        e = next(x for x in bauer_disc.parse(page, {"name": "disc", "url": "u"}) if "Wattal" in x.description)
        self.assertEqual((e.speaker, e.affiliation), ("Sunil Wattal", "Fox School of Business, Temple University"))

    def test_free_text_patterns(self):
        d = ev("[Proposal Defense] Spectral-HGAI", kind="defense",
               desc="In Partial Fulfillment of the Requirements for the Degree of Doctor of Philosophy "
                    "Jeremy Easton-Marks will defend his proposal Spectral-HGAI")
        self.assertEqual(self.assign(d), ("Jeremy Easton-Marks", ""))
        s = ev("[Seminar] Formal Verification", kind="seminar",
               desc="Details Friday 11:00 AM PGH 563 Speaker Jean-Baptiste Jeannin, University of Michigan Abstract: ...")
        self.assertEqual(self.assign(s), ("Jean-Baptiste Jeannin", "University of Michigan"))

    def test_llm_answer_must_appear_in_the_text(self):
        class FakeLLM:
            def __init__(self, ans):
                self.ans = ans

            def extract_speaker(self, e):
                return self.ans

        talk = ev('APeX Talk: Dr. Mim Rahimi - "Critical Minerals"', kind="seminar", desc="Critical minerals ...")
        self.assertEqual(self.assign(talk, FakeLLM({"speaker": "Mim Rahimi", "affiliation": ""})), ("Mim Rahimi", ""))
        made_up = ev("[Seminar] Graph Learning", kind="seminar", desc="A talk about graphs.")
        self.assertEqual(self.assign(made_up, FakeLLM({"speaker": "Jane Doe", "affiliation": "MIT"})), ("", ""))
        inferred = ev("[Proposal Defense] X", kind="defense", desc="Somaia Alhazmi will present her proposal")
        self.assertEqual(self.assign(inferred, FakeLLM({"speaker": "Somaia Alhazmi",
                                                        "affiliation": "University of Houston"})),
                         ("Somaia Alhazmi", ""))  # affiliation not in the text: dropped

    def test_workshops_get_no_guessed_speaker(self):
        e = ev("Microsoft Agent-a-thon: Level 1", kind="workshop", desc="Speaker: none listed")
        self.assertEqual(self.assign(e), ("", ""))


class DedupeTest(unittest.TestCase):
    def test_cross_listed_copies_merge(self):
        a = ev("[Seminar] Learning New Visual Concepts", relevance=0.8)
        a.source = "uh-calendar"
        b = ev("Seminar: Learning new visual concepts", relevance=0.95, desc="longer abstract")
        b.uid, b.source = "other", "cullen"
        merged = dedupe([a, b])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].sources, ["cullen", "uh-calendar"])


class SummaryTest(unittest.TestCase):
    class FakeLLM:
        def __init__(self, out):
            self.out, self.seen = out, []

        def summarize(self, e, text):
            self.seen.append(text)
            return self.out

    def test_only_long_abstracts_without_the_speaker_header(self):
        from aggregator import summaries
        long_ = ev("Talk", desc="CS Seminar. Speaker: Ann Lee, Rice\n\n" + "Graphs are everywhere. " * 30)
        short = ev("Short", desc="CS Seminar. Speaker: Ann Lee")
        llm = self.FakeLLM("A talk about graphs.")
        summaries.assign([long_, short], llm)
        self.assertEqual((long_.summary, short.summary), ("A talk about graphs.", ""))
        self.assertTrue(llm.seen[0].startswith("Graphs are everywhere."))

    def test_llm_down_keeps_previous_summary(self):
        from aggregator import summaries
        e = ev("Talk", desc="Graphs. " * 80)
        e.summary = "From the last run."
        summaries.assign([e], self.FakeLLM(None))
        self.assertEqual(e.summary, "From the last run.")


class DigestTest(unittest.TestCase):
    def setUp(self):
        from aggregator import digest
        self.digest = digest
        self.now = datetime(2027, 1, 25, 7, 30, tzinfo=TZ)  # a Monday morning
        mk = lambda title, days, hour=11, **kw: Event(uid=title, title=title, url="https://e/" + title.split()[0],
                                                      source="t", unit="NSM - CS", kind="seminar",
                                                      start=self.now.replace(hour=hour) + timedelta(days=days), **kw)
        self.events = [mk("Graph talk", 0, speaker="Ann Lee", affiliation="Rice University", summary="Graphs."),
                       mk("Sunday hackathon", 6), mk("Next week talk", 7), mk("Last week talk", -3)]

    def test_this_week_only(self):
        d = self.digest.build(self.events, self.now, "https://site/")
        self.assertEqual([e.title for _, evs in d.days for e in evs], ["Graph talk", "Sunday hackathon"])
        self.assertEqual((d.later, d.week_label), (1, "January 25–31"))
        self.assertEqual(d.days[0][0], "Monday, January 25")

    def test_formats(self):
        d = self.digest.build(self.events, self.now, "https://site/")
        text = self.digest.to_text(d)
        self.assertIn("11:30 AM  Graph talk", text)
        self.assertIn("1 more event coming up", text)
        self.assertIn("Ann Lee · Rice University", text)
        self.assertIn('href="https://e/Graph"', self.digest.to_html(d))
        self.assertIn("<https://e/Graph|Graph talk>", self.digest.to_slack(d)["text"])
        card = self.digest.to_teams(d)["attachments"][0]["content"]
        self.assertEqual(card["type"], "AdaptiveCard")

    def test_send_uses_only_configured_channels(self):
        from unittest import mock
        d = self.digest.build(self.events, self.now)
        with mock.patch.object(self.digest, "_post") as post:
            self.assertEqual(self.digest.send(d, {"DIGEST_SLACK_WEBHOOK": "https://hooks/x"}), ["slack"])
            self.assertEqual(post.call_count, 1)
            self.assertEqual(self.digest.send(d, {}), [])


class DedupeSpeakerTest(unittest.TestCase):
    def test_same_speaker_same_day_merges(self):
        a = ev("Computer Science Distinguished Seminar: Jian Pei", speaker="Jian Pei", relevance=0.9)
        a.source = "cs-seminars"
        b = ev("[Seminar] Trustworthy Data Science at Scale", speaker="Jian Pei", relevance=0.8,
               desc="a much longer abstract than the other copy")
        b.uid, b.source = "cal", "uh-calendar"
        merged = dedupe([a, b])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].sources, ["cs-seminars", "uh-calendar"])

    def test_panels_and_other_days_do_not_merge(self):
        p1 = ev("Panel A", speaker="Ann Lee, Bo Chen and Cy Diaz")
        p2 = ev("Panel B", speaker="Ann Lee, Bo Chen and Cy Diaz")
        p2.uid = "p2"
        self.assertEqual(len(dedupe([p1, p2])), 2)
        d1 = ev("Talk one", speaker="Ann Lee")
        d2 = ev("Talk two", speaker="Ann Lee")
        d2.uid, d2.start = "d2", d2.start + timedelta(days=1)
        self.assertEqual(len(dedupe([d1, d2])), 2)


class OutputTest(unittest.TestCase):
    def test_ics_lines_are_folded_and_escaped(self):
        e = ev("A, very; long title " + "x" * 120, desc="line1\nline2")
        text = output.to_ics([e], "Cal", datetime(2027, 1, 1, tzinfo=TZ))
        for line in text.split("\r\n"):
            self.assertLessEqual(len(line.encode()), 75)
        self.assertIn("SUMMARY:A\\, very\\; long", text)
        self.assertIn("DTSTART:20270120T170000Z", text)


class RunTest(unittest.TestCase):
    def test_failed_source_keeps_previous_upcoming_events(self):
        import tempfile

        from unittest import mock

        now = datetime(2027, 1, 10, 9, tzinfo=TZ)
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            old = ev("[Seminar] Graph Neural Networks", unit="NSM - CS")
            old.source, old.first_seen = "broken", "2027-01-01T00:00:00-06:00"
            output.write_json(out / "events.json", [old], {})
            cfg = {"classifier": CCFG, "source": [{"name": "broken", "type": "cullen", "url": "http://127.0.0.1:9/"}]}
            with mock.patch("aggregator.sources.cullen.get", side_effect=RuntimeError("down")), \
                    self.assertLogs("aggregator.pipeline", "ERROR"):
                status = run(cfg, Path(d), out, use_llm=False, now=now)
            self.assertFalse(status["sources"]["broken"]["ok"])
            data = json.loads((out / "events.json").read_text())
            self.assertEqual([e["title"] for e in data["events"]], [old.title])
            self.assertEqual(data["events"][0]["first_seen"], old.first_seen)


class HealthTest(unittest.TestCase):
    def test_alert_after_two_bad_runs_and_reset_on_recovery(self):
        import tempfile

        from aggregator.pipeline import _health

        bad = {"sources": {"a": {"ok": False, "error": "HTTP 500"}, "b": {"ok": True, "warning": "returned 0 events"},
                           "c": {"ok": True}}, "llm": {"calls": 3, "errors": 3, "gave_up": True, "model": "m"}}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "health.json"
            self.assertEqual(_health(bad, path, {}), [])
            alerts = _health(bad, path, {})
            self.assertEqual([(x["what"], x["runs"]) for x in alerts], [("a", 2), ("b", 2), ("llm", 2)])
            good = {"sources": {"a": {"ok": True}, "b": {"ok": True}, "c": {"ok": True}}}
            self.assertEqual(_health(good, path, {}), [])
            self.assertEqual(_health(bad, path, {}), [])  # counting starts over


class HealthCheckScriptTest(unittest.TestCase):
    def test_stale_and_alerts(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("hc", ROOT / "scripts" / "health_check.py")
        hc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hc)
        now = datetime(2027, 1, 10, 12, tzinfo=TZ)
        fresh = {"generated": (now - timedelta(hours=5)).isoformat(), "alerts": []}
        self.assertEqual(hc.check(fresh, now), [])
        stale = {"generated": (now - timedelta(hours=50)).isoformat(),
                 "alerts": [{"what": "llm", "runs": 3, "detail": "unreachable"}]}
        problems = hc.check(stale, now)
        self.assertIn("50 hours", problems[0])
        self.assertTrue(problems[1].startswith("The LLM: unreachable (3 runs"))


class SubmissionTest(unittest.TestCase):
    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("sub", ROOT / "scripts" / "submission.py")
        self.sub = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.sub)

    def body(self, when, title="Intro to LLM Agents Workshop"):
        return (f"### Event title\n\n{title}\n\n### Date and time\n\n{when}\n\n### Location\n\n_No response_\n\n"
                "### Host (department, college, or student organization)\n\nACM@UH\n")

    def test_formats_people_type(self):
        for when, start, end in [("2027-02-12 11:30–12:45", (11, 30), (12, 45)),
                                 ("Feb 12, 2027 2:00-3:30 PM", (14, 0), (15, 30)),
                                 ("2/12/2027 1:00 - 2:00", (13, 0), (14, 0)),
                                 ("2027-02-12 at noon", (12, 0), (13, 0))]:
            ev, _ = self.sub.parse(self.body(when))
            self.assertEqual(((ev["start"].hour, ev["start"].minute), (ev["end"].hour, ev["end"].minute)),
                             (start, end), when)
            self.assertEqual((ev["unit"], ev["location"], ev["kind"]), ("ACM@UH", "", "workshop"))

    def test_unreadable_date_explains(self):
        ev, msg = self.sub.parse(self.body("next Friday afternoon"))
        self.assertIsNone(ev)
        self.assertIn("couldn't read a date", msg)

    def test_toml_round_trip(self):
        ev, _ = self.sub.parse(self.body("2027-02-12 11:30–12:45", title='Talk on "agents" \\ tools'))
        data = tomllib.loads(self.sub.to_toml(ev, 7))
        self.assertEqual(data["event"][0]["title"], 'Talk on "agents" \\ tools')


class EvaluateTest(unittest.TestCase):
    def test_scores_and_scales_misses_from_the_rejected_sample(self):
        import csv
        import tempfile

        from aggregator import evaluate

        good = ev("Machine Learning Seminar", unit="NSM - CS")            # kept by rules, relevant
        bad = ev("Deep Learning Lunch for Alumni", unit="Alumni")          # kept by rules, labelled n
        miss = ev("Quantum Annealing Hour", unit="NSM - Physics")          # rejected by rules, relevant
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            with (out / "events.jsonl").open("w") as f:
                f.write(json.dumps({"_strata": {"kept": 2, "borderline": 0, "rejected": 10}}) + "\n")
                for e in (good, bad, miss):
                    f.write(json.dumps(e.to_dict()) + "\n")
            with (out / "labels.csv").open("w", newline="") as f:
                w = csv.DictWriter(f, evaluate.FIELDS)
                w.writeheader()
                for e, y, st in ((good, "y", "kept"), (bad, "n", "kept"), (miss, "Yes", "rejected")):
                    w.writerow({"uid": e.uid, "label": y, "stratum": st, "title": e.title})
            r = evaluate.evaluate({"classifier": CCFG}, ROOT, out, use_llm=False)["rules"]
        self.assertEqual(r["missed"], ["Quantum Annealing Hour"])
        self.assertEqual(r["missed_estimated_overall"], 10.0)  # the 1 labelled rejected event stands for 10
        self.assertEqual(r["kept_wrongly"], ["Deep Learning Lunch for Alumni"])
        self.assertEqual(r["precision"], 0.5)
        self.assertEqual(r["recall"], round(1 / 11, 3))


class PeopleTest(unittest.TestCase):
    def test_public_profiles_hold_only_the_agreed_fields(self):
        people = json.loads((ROOT / "docs" / "data" / "people.json").read_text(encoding="utf-8"))["people"]
        self.assertTrue(people)
        for p in people:
            # No paper totals or venue ranks on the public site.
            self.assertEqual(set(p), {"id", "name", "sort_name", "url", "scholar", "summary", "groups",
                                      "topics", "keywords", "papers"}, p["name"])
            self.assertLessEqual(len(p["papers"]), 5, p["name"])
            for x in p["papers"]:
                self.assertEqual(set(x), {"title", "authors", "venue", "year", "url"}, x["title"])
                self.assertRegex(x["url"], r"^https?://")
            self.assertTrue(p["summary"] and p["groups"], p["name"])
            self.assertTrue(p["url"].startswith("https://www.uh.edu/"), p["name"])
        self.assertEqual(len({p["id"] for p in people}), len(people))


if __name__ == "__main__":
    unittest.main()
