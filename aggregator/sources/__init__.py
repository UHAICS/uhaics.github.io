"""Source adapters. Each exposes fetch(cfg: dict, now: datetime, root: Path) -> list[Event]."""

from . import cullen, manual, moderncampus

ADAPTERS = {
    "moderncampus": moderncampus.fetch,
    "cullen": cullen.fetch,
    "manual": manual.fetch,
}
