import json
import tomllib
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from aggregator import output
from aggregator.classify import classify, detect_kind, rule_score
from aggregator.model import TZ, Event
from aggregator.pipeline import dedupe, run
from aggregator.sources import bauer_disc, cullen, ece_speakers, moderncampus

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

    def test_kinds(self):
        self.assertEqual(detect_kind("[Proposal Defense] Something"), "defense")
        self.assertEqual(detect_kind("Computer Science Distinguished Seminar"), "seminar")
        self.assertEqual(detect_kind("ICPC South Central - Regional Contest"), "competition")


class DedupeTest(unittest.TestCase):
    def test_cross_listed_copies_merge(self):
        a = ev("[Seminar] Learning New Visual Concepts", relevance=0.8)
        a.source = "uh-calendar"
        b = ev("Seminar: Learning new visual concepts", relevance=0.95, desc="longer abstract")
        b.uid, b.source = "other", "cullen"
        merged = dedupe([a, b])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].sources, ["cullen", "uh-calendar"])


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


if __name__ == "__main__":
    unittest.main()
