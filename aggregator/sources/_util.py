"""Helpers shared by the HTML page adapters."""

from __future__ import annotations

import hashlib
import html
import re
from datetime import date, datetime, timedelta

from ..model import TZ, Event

MONTHS = {m: i for i, m in enumerate(
    "january february march april may june july august september october november december".split(), 1)}
MONTH_RX = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()


def text(s: str) -> str:
    """HTML fragment -> one line of plain text."""
    s = re.sub(r"<!--.*?-->", " ", s, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).replace("\xa0", " ").strip()


def lines(s: str) -> list[str]:
    """HTML -> non-empty text lines (block tags and <br> become line breaks)."""
    s = re.sub(r"<!--.*?-->|<script.*?</script>|<style.*?</style>", " ", s, flags=re.S)
    s = re.sub(r"\s+", " ", s)  # source line breaks are not text line breaks
    s = re.sub(r"<br\s*/?>|</?(?:p|div|li|tr|td|h\d|ul|ol|table|section|article)[^>]*>", "\n", s, flags=re.I)
    s = html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ")
    return [re.sub(r"\s+", " ", x).strip() for x in s.split("\n") if x.strip()]


def month_num(name: str) -> int:
    name = name.lower().rstrip(".")
    return next(v for k, v in MONTHS.items() if k.startswith(name[:3]))


def parse_date(s: str, default_year: int | None = None) -> date | None:
    """'December 4, 2026', 'Dec 4 2026', '12/04/26', '2026-12-04', 'October 7' (+ default_year).

    If the string names a weekday that doesn't match the date, and the following
    year matches, the year is assumed to be a typo (e.g. 'Friday January 22, 2026').
    """
    d = None
    if m := re.search(r"(\d{4})-(\d\d)-(\d\d)", s):
        d = date(*map(int, m.groups()))
    elif m := re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b", s):
        mo, dy, yr = map(int, m.groups())
        d = date(yr + 2000 if yr < 100 else yr, mo, dy)
    elif m := re.search(rf"\b({MONTH_RX})\s*(\d{{1,2}})(?:st|nd|rd|th)?\b,?\s*(\d{{4}})?", s, re.I):
        yr = int(m.group(3)) if m.group(3) else default_year
        if yr is None:
            return None
        d = date(yr, month_num(m.group(1)), int(m.group(2)))
    if d is None:
        return None
    named = next((i for i, w in enumerate(WEEKDAYS) if re.search(rf"\b{w}\b", s, re.I)), None)
    if named is not None and d.weekday() != named:
        try:
            nxt = d.replace(year=d.year + 1)
            if nxt.weekday() == named:
                return nxt
        except ValueError:
            pass
    return d


_CLOCK = r"(\d{1,2})(?::(\d\d))?\s*([ap])?\.?\s*m?\.?"


def parse_times(s: str) -> tuple[tuple[int, int], tuple[int, int] | None] | None:
    """'11 AM', '2:30 PM', '12:00PM – 1:00PM', '4-5 PM', '11:00 - 12:00 PM', '10:30-12:00'."""
    m = re.search(_CLOCK + r"\s*(?:-|–|—|to)\s*" + _CLOCK, s, re.I)
    if m:
        h1, m1, ap1, h2, m2, ap2 = m.groups()
        if ap1 or ap2 or ":" in m.group(0):
            end = _to24(int(h2), int(m2 or 0), ap2)
            start = _to24(int(h1), int(m1 or 0), ap1 or ap2)
            if start > end and not ap1 and ap2 and ap2.lower() == "p":  # "11:00 - 12:00 PM"
                start = _to24(int(h1), int(m1 or 0), "a")
            return start, end
    m = re.search(r"(\d{1,2})(?::(\d\d))?\s*([ap])\.?\s*m\b\.?", s, re.I)
    if m:
        return _to24(int(m.group(1)), int(m.group(2) or 0), m.group(3)), None
    return None


def _to24(h: int, m: int, ap: str | None) -> tuple[int, int]:
    if ap:
        ap = ap.lower()
        if ap == "p" and h != 12:
            h += 12
        elif ap == "a" and h == 12:
            h = 0
    elif h < 8:  # bare "1:00" in a seminar listing means afternoon
        h += 12
    return h, m


def at(d: date, hm: tuple[int, int]) -> datetime:
    return datetime(d.year, d.month, d.day, hm[0], hm[1], tzinfo=TZ)


def make_event(cfg: dict, *, title: str, d: date, times=None, default_times=None, url: str = "",
               location: str = "", description: str = "", kind: str = "seminar", key: str = "",
               speaker: str = "", affiliation: str = "") -> Event:
    """Build an Event; times/default_times are parse_times() results."""
    times = times or default_times
    if times:
        start = at(d, times[0])
        end = at(d, times[1]) if times[1] else start + timedelta(hours=1)
        all_day = False
    else:
        start, end, all_day = datetime(d.year, d.month, d.day, tzinfo=TZ), None, True
    uid_key = f"{cfg['name']}|{d.isoformat()}|{key or title}"
    return Event(
        uid=f"{cfg['name']}:" + hashlib.sha1(uid_key.encode()).hexdigest()[:16],
        title=title,
        start=start,
        end=end,
        all_day=all_day,
        url=url or cfg.get("page_url") or cfg["url"],
        source=cfg["name"],
        unit=cfg.get("unit", ""),
        location=location or cfg.get("location", ""),
        description=description[:2000],
        kind=kind,
        speaker=speaker,
        affiliation=affiliation,
    )


def in_window(ev: Event, cfg: dict, now: datetime | None) -> bool:
    if now is None:
        return True
    return now - timedelta(days=cfg.get("days_back", 120)) <= ev.start <= now + timedelta(days=cfg.get("days_ahead", 365))
