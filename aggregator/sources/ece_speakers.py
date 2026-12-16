"""ECE Speaker Series (www.ece.uh.edu/research/ece-speaker-series).

Not listed in the Cullen events table. Each entry has the speaker, the talk title
(linking to a PDF flyer), a date and a location. The page goes back to 2014, so
only entries newer than days_back are kept.

Also used for IST (www.ist.uh.edu/research/seminars), which has the same layout.

Gotcha: the <time datetime="..."> attribute is unreliable: ECE writes local time
with a "Z" (11:15:00Z shown as 11:15am) while IST writes real UTC (15:30:00Z
shown as 10:30am). The displayed text "MM/DD/YYYY - h:mmam" is used instead.
"""

from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime, timedelta
from pathlib import Path

from ..http import get
from ..model import Event
from ._util import at, parse_date, parse_times

ITEM = re.compile(r'<li class="row[^"]*">(.*?)</li>|<tr[^>]*>(.*?)</tr>', re.S)  # ECE: <li>, IST: <tr>
NAME = re.compile(r'class="people-name">(.*?)</div>', re.S)
LINK = re.compile(r'<a href="([^"]+)"[^>]*>(.*?)</a>', re.S)
TIME = re.compile(r'<time [^>]*>\s*(\d{1,2}/\d{1,2}/\d{4})\s*-\s*(\d{1,2}:\d\d\s*[ap]m)', re.I)
LOCATION = re.compile(r'field__label">Location</span>(.*?)</div>', re.S)


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def parse(page: str, cfg: dict, now: datetime | None = None) -> list[Event]:
    m = re.match(r"https?://[^/]+", cfg["url"])
    base = cfg.get("base_url") or (m.group(0) if m else "https://www.ece.uh.edu")
    cutoff = now - timedelta(days=cfg.get("days_back", 120)) if now else None
    events = []
    for li, tr in ITEM.findall(page):
        item = li or tr
        t, link = TIME.search(item), LINK.search(item)
        if not (t and link):
            continue
        hm = parse_times(t.group(2))[0]
        start = at(parse_date(t.group(1)), hm)
        if cutoff and start < cutoff:
            continue
        url = html.unescape(link.group(1))
        if url.startswith("/"):
            url = base + url
        speaker = _text(NAME.search(item).group(1)) if NAME.search(item) else ""
        loc = LOCATION.search(item)
        uid = f"{cfg['name']}:" + hashlib.sha1(f"{url}|{start.isoformat()}".encode()).hexdigest()[:16]
        events.append(
            Event(
                uid=uid,
                title=_text(link.group(2)),
                start=start,
                end=start + timedelta(hours=1),
                url=url,
                source=cfg["name"],
                unit=cfg.get("unit", "Cullen - ECE"),
                location=_text(loc.group(1)) if loc else "",
                description=f"{cfg.get('series', 'ECE Speaker Series')}. Speaker: {speaker}" if speaker else cfg.get("series", "ECE Speaker Series"),
                kind="seminar",
                speaker=speaker,
            )
        )
    return events


def fetch(cfg: dict, now: datetime, root: Path) -> list[Event]:
    return parse(get(cfg["url"]), cfg, now)
