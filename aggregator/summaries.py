"""One-line summaries of long abstracts, shown under the title (LLM only; nothing without it)."""

from __future__ import annotations

import re

from .model import Event

MIN_CHARS = 400  # shorter descriptions are already readable at a glance


def abstract(ev: Event) -> str:
    """The description without the "Series. Speaker: ..." header our sources put first."""
    text = ev.description
    if text.split("\n", 1)[0].count("Speaker:"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
    return re.sub(r"\s+", " ", text).strip()


def assign(events: list[Event], llm=None) -> None:
    if not llm:
        return
    for ev in events:
        text = abstract(ev)
        if len(text) < MIN_CHARS:
            ev.summary = ""
            continue
        out = llm.summarize(ev, text)
        if out is not None:  # None = LLM unavailable: keep what the last run wrote
            ev.summary = out
