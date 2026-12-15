"""Writers for events.json, events.ics, feed.xml and status.json."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape

from .model import Event

PRODID = "-//uh-computing-events//aggregator//EN"


def write_json(path: Path, events: list[Event], meta: dict) -> None:
    payload = {**meta, "events": [e.to_dict() for e in events]}
    path.write_text(json.dumps(payload, indent=1, ensure_ascii=False))


def _ics_text(s: str) -> str:
    return (
        s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
        .replace("\r\n", "\\n").replace("\n", "\\n")
    )


def _fold(line: str) -> list[str]:
    """RFC 5545: lines are at most 75 octets; continuation lines start with a space."""
    out, cur, size = [], "", 0
    for ch in line:
        n = len(ch.encode())
        if size + n > (75 if not out else 74):
            out.append(cur)
            cur, size = "", 0
        cur += ch
        size += n
    out.append(cur)
    return [out[0]] + [" " + x for x in out[1:]]


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def to_ics(events: list[Event], name: str, now: datetime) -> str:
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH", f"X-WR-CALNAME:{_ics_text(name)}", "X-WR-TIMEZONE:America/Chicago",
        "REFRESH-INTERVAL;VALUE=DURATION:PT6H", "X-PUBLISHED-TTL:PT6H",
    ]
    for e in events:
        lines += ["BEGIN:VEVENT", f"UID:{e.uid}@uh-computing-events", f"DTSTAMP:{_utc(now)}"]
        if e.all_day:
            end = e.end or e.start
            lines.append(f"DTSTART;VALUE=DATE:{e.start:%Y%m%d}")
            lines.append(f"DTEND;VALUE=DATE:{(end + timedelta(days=1)):%Y%m%d}")
        else:
            lines.append(f"DTSTART:{_utc(e.start)}")
            lines.append(f"DTEND:{_utc(e.end or e.start + timedelta(hours=1))}")
        desc = "\n\n".join(x for x in (e.description, f"Posted by: {e.unit}", e.url) if x)
        lines.append(f"SUMMARY:{_ics_text(e.title)}")
        if e.location:
            lines.append(f"LOCATION:{_ics_text(e.location)}")
        if e.url:
            lines.append(f"URL:{e.url}")
        lines.append(f"DESCRIPTION:{_ics_text(desc)}")
        cats = [e.kind, *e.topics]
        lines.append("CATEGORIES:" + ",".join(_ics_text(c) for c in cats))
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(f for line in lines for f in _fold(line)) + "\r\n"


def to_rss(events: list[Event], title: str, site_url: str, now: datetime) -> str:
    """Newest-added first, so feed readers surface newly announced events."""
    items = []
    for e in events:
        when = e.start.strftime("%a %b %-d, %Y") + ("" if e.all_day else e.start.strftime(", %-I:%M %p"))
        body = f"{when} · {e.unit}" + (f" · {e.location}" if e.location else "")
        if e.description:
            body += "\n\n" + e.description[:600]
        pub = datetime.fromisoformat(e.first_seen) if e.first_seen else now
        items.append(
            "<item>"
            f"<title>{escape(e.title)}</title>"
            f"<link>{escape(e.url or site_url)}</link>"
            f"<guid isPermaLink=\"false\">{escape(e.uid)}</guid>"
            f"<pubDate>{format_datetime(pub)}</pubDate>"
            f"<category>{escape(e.kind)}</category>"
            f"<description>{escape(body)}</description>"
            "</item>"
        )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<rss version="2.0"><channel>'
        f"<title>{escape(title)}</title><link>{escape(site_url)}</link>"
        "<description>Newly announced computing and AI events at the University of Houston</description>"
        f"<lastBuildDate>{format_datetime(now)}</lastBuildDate>"
        + "".join(items) + "</channel></rss>\n"
    )
