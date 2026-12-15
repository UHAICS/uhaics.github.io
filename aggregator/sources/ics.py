"""Any iCalendar (.ics) feed, e.g. the public Google Calendars embedded on department pages.

For a Google Calendar embed (calendar.google.com/calendar/embed?src=<id>) the feed is
https://calendar.google.com/calendar/ical/<id>/public/basic.ics

Recurring events (RRULE) contribute only their first occurrence: the department
seminar calendars we read list each talk as a separate event.
"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from ..http import get
from ..model import TZ, Event
from ._util import in_window, text

log = logging.getLogger(__name__)
PROP = re.compile(r"^([A-Z][A-Z0-9-]*)((?:;[^:]*)?):(.*)$")


def _unescape(v: str) -> str:
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), v)


def _dt(params: str, value: str) -> tuple[datetime, bool]:
    if "VALUE=DATE" in params and "VALUE=DATE-TIME" not in params or re.fullmatch(r"\d{8}", value):
        d = datetime.strptime(value[:8], "%Y%m%d")
        return d.replace(tzinfo=TZ), True
    naive = datetime.strptime(value.rstrip("Z")[:15], "%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        return naive.replace(tzinfo=timezone.utc).astimezone(TZ), False
    m = re.search(r"TZID=([^;:]+)", params)
    try:
        tz = ZoneInfo(m.group(1).strip('"')) if m else TZ
    except Exception:
        tz = TZ
    return naive.replace(tzinfo=tz).astimezone(TZ), False


def parse(feed: str, cfg: dict, now: datetime | None = None) -> list[Event]:
    feed = re.sub(r"\r?\n[ \t]", "", feed)  # unfold continuation lines
    events = []
    for block in re.findall(r"BEGIN:VEVENT\r?\n(.*?)END:VEVENT", feed, re.S):
        props: dict[str, tuple[str, str]] = {}
        for line in block.splitlines():
            m = PROP.match(line.strip())
            if m and m.group(1) not in props:
                props[m.group(1)] = (m.group(2), m.group(3))
        if "DTSTART" not in props or props.get("STATUS", ("", ""))[1].upper() == "CANCELLED":
            continue
        try:
            start, all_day = _dt(*props["DTSTART"])
            end = _dt(*props["DTEND"])[0] if "DTEND" in props else None
        except ValueError as e:
            log.warning("%s: bad date in %s: %s", cfg["name"], props.get("SUMMARY"), e)
            continue
        if all_day and end:
            end -= timedelta(days=1)  # DTEND of an all-day event is exclusive
        summary = _unescape(props.get("SUMMARY", ("", ""))[1]).strip()
        if not summary:
            continue
        description = text(_unescape(props.get("DESCRIPTION", ("", ""))[1]).replace("\n", "<br>"))
        uid = props.get("UID", ("", summary))[1]
        ev = Event(
            uid=f"{cfg['name']}:" + hashlib.sha1(f"{uid}|{start.isoformat()}".encode()).hexdigest()[:16],
            title=summary,
            start=start,
            end=end,
            all_day=all_day,
            url=_unescape(props.get("URL", ("", ""))[1]) or cfg.get("page_url", ""),
            source=cfg["name"],
            unit=cfg.get("unit", ""),
            location=_unescape(props.get("LOCATION", ("", ""))[1]).strip(),
            description=description[:2000],
        )
        if in_window(ev, cfg, now):
            events.append(ev)
    return events


def fetch(cfg: dict, now: datetime, root: Path) -> list[Event]:
    return parse(get(cfg["url"]), cfg, now)
