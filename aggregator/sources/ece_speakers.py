"""ECE Speaker Series (www.ece.uh.edu/research/ece-speaker-series).

Not listed in the Cullen events table. Each entry has the speaker, the talk title
(linking to a PDF flyer), a date and a location. The page goes back to 2014, so
only entries newer than days_back are kept.

Gotcha: <time datetime="2026-11-20T11:15:00Z"> carries a "Z" but is local
Houston time (the page shows 11:15am), so the offset is ignored.
"""

from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime, timedelta
from pathlib import Path

from ..http import get
from ..model import TZ, Event

ITEM = re.compile(r'<li class="row[^"]*">(.*?)</li>', re.S)
NAME = re.compile(r'class="people-name">(.*?)</div>', re.S)
LINK = re.compile(r'<a href="([^"]+)"[^>]*>(.*?)</a>', re.S)
TIME = re.compile(r'<time datetime="(\d{4}-\d\d-\d\dT\d\d:\d\d)')
LOCATION = re.compile(r'field__label">Location</span>(.*?)</div>', re.S)


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def parse(page: str, cfg: dict, now: datetime | None = None) -> list[Event]:
    base = cfg.get("base_url", "https://www.ece.uh.edu")
    cutoff = now - timedelta(days=cfg.get("days_back", 120)) if now else None
    events = []
    for item in ITEM.findall(page):
        t, link = TIME.search(item), LINK.search(item)
        if not (t and link):
            continue
        start = datetime.fromisoformat(t.group(1)).replace(tzinfo=TZ)
        if cutoff and start < cutoff:
            continue
        url = html.unescape(link.group(1))
        if url.startswith("/"):
            url = base + url
        speaker = _text(NAME.search(item).group(1)) if NAME.search(item) else ""
        loc = LOCATION.search(item)
        uid = "ece:" + hashlib.sha1(f"{url}|{start.isoformat()}".encode()).hexdigest()[:16]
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
                description=f"ECE Speaker Series. Speaker: {speaker}" if speaker else "ECE Speaker Series",
                kind="seminar",
            )
        )
    return events


def fetch(cfg: dict, now: datetime, root: Path) -> list[Event]:
    return parse(get(cfg["url"]), cfg, now)
