"""UH-wide public calendar (Modern Campus / Omni CMS calendar API).

The widget on www.uh.edu/calendar/ and on department pages (e.g. the CS events
page) reads from this API; departments are just categories inside one calendar.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..http import get_json
from ..model import TZ, Event

API = "https://api.calendar.moderncampus.net/pubcalendar/{calendar_id}/events"
log = logging.getLogger(__name__)


def _utc(s: str) -> datetime:
    # The API returns naive UTC timestamps such as "2026-12-04T17:00".
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).astimezone(TZ)


def _date(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def parse(items: list[dict], cfg: dict) -> list[Event]:
    excluded = [re.compile(p) for p in cfg.get("exclude_category_patterns", [])]
    default_url = cfg.get("event_url", "https://www.uh.edu/calendar/#event-details/{id}")
    category_urls = cfg.get("category_urls", {})
    events = []
    for it in items:
        category = it.get("categoryName") or ""
        if any(p.search(category) for p in excluded):
            continue
        if (it.get("status") or "CONFIRMED") != "CONFIRMED":
            continue
        if it.get("startDatetime"):
            start, all_day = _utc(it["startDatetime"]), False
            end = _utc(it["endDatetime"]) if it.get("endDatetime") else None
        elif it.get("startDate"):
            start, all_day = _date(it["startDate"]), True
            end = _date(it["endDate"]) if it.get("endDate") else None
        else:
            continue
        location = " ".join(x for x in (it.get("location"), it.get("locationRoom")) if x)
        events.append(
            Event(
                # Recurring events share an id, so the start time is part of the uid.
                uid=f"uhcal:{it['id']}:{start.strftime('%Y%m%dT%H%M')}",
                title=(it.get("title") or "").strip(),
                start=start,
                end=end,
                all_day=all_day,
                url=category_urls.get(category, default_url).format(id=it["id"]),
                source=cfg["name"],
                unit=category,
                location=location,
                description=(it.get("descriptionText") or "").strip()[:2000],
                tags=list(it.get("tags") or []),
            )
        )
    return events


def fetch(cfg: dict, now: datetime, root: Path) -> list[Event]:
    count = int(cfg.get("max_events", 3000))
    params = {
        "start": (now - timedelta(days=cfg.get("days_back", 14))).date().isoformat(),
        "end": (now + timedelta(days=cfg.get("days_ahead", 180))).date().isoformat(),
        "count": count,
    }
    items = get_json(API.format(calendar_id=cfg["calendar_id"]), params)
    if len(items) >= count:
        log.warning("%s: hit max_events=%d; results may be truncated", cfg["name"], count)
    return parse(items, cfg)
