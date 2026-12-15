"""Cullen College of Engineering "Upcoming Events / Seminars" table (www.egr.uh.edu/events).

Covers all engineering departments (ECE, Engineering Technology incl. computer
engineering technology, IST, BME, ...). Titles are prefixed with the unit, e.g. "[ECE] ...".
"""

from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime
from pathlib import Path

from ..http import get
from ..model import TZ, Event

ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
TIME = re.compile(r'<time datetime="([^"]+)"')
TITLE_CELL = re.compile(r'views-field-title[^>]*>(.*?)</td>', re.S)
LINK = re.compile(r'<a href="([^"]+)"[^>]*>(.*?)</a>', re.S)
PREFIX = re.compile(r"^\[([^\]]+)\]\s*")


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def parse(page: str, cfg: dict) -> list[Event]:
    base = cfg.get("base_url", "https://www.egr.uh.edu")
    events = []
    for row in ROW.findall(page):
        t, cell = TIME.search(row), TITLE_CELL.search(row)
        if not (t and cell):
            continue
        link = LINK.search(cell.group(1))
        title = _text(link.group(2) if link else cell.group(1))
        url = html.unescape(link.group(1)) if link else cfg["url"]
        if url.startswith("/"):
            url = base + url
        start = datetime.fromisoformat(t.group(1)).astimezone(TZ)
        m = PREFIX.match(title)
        unit = f"Cullen - {m.group(1)}" if m else "Cullen College of Engineering"
        uid = "cullen:" + hashlib.sha1(f"{url}|{start.isoformat()}".encode()).hexdigest()[:16]
        events.append(
            Event(uid=uid, title=title, start=start, url=url, source=cfg["name"], unit=unit)
        )
    return events


def fetch(cfg: dict, now: datetime, root: Path) -> list[Event]:
    return parse(get(cfg["url"]), cfg)
