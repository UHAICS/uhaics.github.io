"""Hand-entered events (manual_events.toml): for units without a feed, e.g. Bauer, student orgs."""

from __future__ import annotations

import hashlib
from .._compat import tomllib
from datetime import datetime
from pathlib import Path

from ..model import TZ, Event


def _dt(v) -> datetime:
    if isinstance(v, str):
        v = datetime.fromisoformat(v)
    elif not isinstance(v, datetime):  # TOML local date
        v = datetime(v.year, v.month, v.day)
    return v if v.tzinfo else v.replace(tzinfo=TZ)


def fetch(cfg: dict, now: datetime, root: Path) -> list[Event]:
    path = root / cfg.get("path", "manual_events.toml")
    if not path.exists():
        return []
    data = tomllib.loads(path.read_text())
    events = []
    for e in data.get("event", []):
        start = _dt(e["start"])
        uid = "manual:" + hashlib.sha1(f"{e['title']}|{start.isoformat()}".encode()).hexdigest()[:16]
        events.append(
            Event(
                uid=uid,
                title=e["title"],
                start=start,
                end=_dt(e["end"]) if e.get("end") else None,
                all_day=bool(e.get("all_day", False)),
                url=e.get("url", ""),
                source=cfg["name"],
                unit=e.get("unit", "Manual"),
                location=e.get("location", ""),
                description=e.get("description", ""),
                tags=list(e.get("tags", [])) + ["manual"],
                kind=e.get("kind", "event"),
            )
        )
    return events
