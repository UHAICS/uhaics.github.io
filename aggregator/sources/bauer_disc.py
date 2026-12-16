"""Bauer DISC (Decision & Information Sciences) Research Seminar Series.

www.bauer.uh.edu/departments/disc/seminars/ is one static table:
  cell 1: date <br> room <br> "10:30-12:00" (no am/pm)
  cell 2: <b>speaker</b> <br> affiliation
  cell 3: topic text, then an <li> holding the abstract (topic may be empty or "TBA")
The faculty-host column is commented out in the HTML.

The uid uses date + speaker, so when a "TBA" topic is filled in, the event is
updated in place instead of appearing twice.
"""

from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime, timedelta
from pathlib import Path

from ..http import get
from ..model import TZ, Event
from ._util import parse_times

ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
DATE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def _room(room: str) -> str:
    """ "MH 118" / "118 MH" -> "Melcher Hall 118" """
    m = re.fullmatch(r"MH\s+(\S+)|(\S+)\s+MH", room)
    return f"Melcher Hall {m.group(1) or m.group(2)}" if m else room


def parse(page: str, cfg: dict, now: datetime | None = None) -> list[Event]:
    page = re.sub(r"<!--.*?-->", "", page, flags=re.S)
    cutoff = now - timedelta(days=cfg.get("days_back", 120)) if now else None
    events = []
    for row in ROW.findall(page):
        cells = CELL.findall(row)
        if len(cells) < 3:
            continue
        d = DATE.search(cells[0])
        if not d:
            continue
        month, day, year = map(int, d.groups())
        parts = [_text(p) for p in re.split(r"<br\s*/?>", cells[0])]
        room = parts[1] if len(parts) > 1 else ""
        t = parse_times(" ".join(parts[1:]))  # "10:30-12:00" (DISC) or "11:00AM-12:30PM" (Marketing)
        if t:
            start = datetime(year, month, day, *t[0], tzinfo=TZ)
            end = datetime(year, month, day, *t[1], tzinfo=TZ) if t[1] else start + timedelta(hours=1)
        else:
            start = datetime(year, month, day, tzinfo=TZ)
            end = None
        if cutoff and start < cutoff:
            continue

        b = re.search(r"<b>(.*?)</b>", cells[1], re.S)
        speaker = _text(b.group(1)) if b else _text(cells[1])
        affiliation = _text(cells[1][b.end():]) if b else ""
        # For the site: without <b>, the cell is "Name[, job title] <br> affiliation".
        if b:
            clean_speaker, clean_affil = speaker, affiliation
        else:
            parts = re.split(r"<br\s*/?>", cells[1], maxsplit=1)
            clean_speaker = _text(parts[0]).split(",")[0]
            clean_affil = _text(parts[1]) if len(parts) > 1 else ""

        topic_html, _, abstract_html = cells[2].partition("<li")
        topic = _text(topic_html)
        abstract = _text(re.sub(r"<h4.*?</h4>", "", abstract_html, flags=re.S))
        if abstract.upper() == "TBA" or abstract.startswith(">"):
            abstract = abstract.lstrip(">").strip()
            abstract = "" if abstract.upper() == "TBA" else abstract
        speaker_short = speaker.split(",")[0]
        series = cfg.get("series", "DISC Research Seminar")
        title = topic if topic and topic.upper() not in ("TBA", "TBD") else f"{series}: {speaker_short}"

        desc = f"Bauer {series}. Speaker: {speaker}"
        if affiliation:
            desc += f", {affiliation}"
        if abstract:
            desc += f"\n\n{abstract}"
        uid = "bauer-disc:" + hashlib.sha1(f"{start.date()}|{speaker_short}".encode()).hexdigest()[:16]
        events.append(
            Event(
                uid=uid,
                title=title,
                start=start,
                end=end,
                all_day=not t,
                url=cfg["url"],
                source=cfg["name"],
                unit=cfg.get("unit", "Bauer - DISC"),
                location=_room(room),
                description=desc[:2000],
                kind="seminar",
                speaker=clean_speaker,
                affiliation=clean_affil,
            )
        )
    return events


def fetch(cfg: dict, now: datetime, root: Path) -> list[Event]:
    return parse(get(cfg["url"]), cfg, now)
