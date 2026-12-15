"""Source adapters. Each exposes fetch(cfg: dict, now: datetime, root: Path) -> list[Event]."""

from . import bauer_disc, cullen, ece_speakers, ics, manual, moderncampus, pages

ADAPTERS = {
    "moderncampus": moderncampus.fetch,
    "cullen": cullen.fetch,
    "ece_speakers": ece_speakers.fetch,
    "bauer_disc": bauer_disc.fetch,
    "ics": ics.fetch,
    "page": pages.fetch,
    "manual": manual.fetch,
}
