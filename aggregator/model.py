from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Chicago")


@dataclass
class Event:
    uid: str
    title: str
    start: datetime  # timezone-aware
    url: str
    source: str  # name of the source in config.toml
    unit: str = ""  # department / office that posted it
    end: datetime | None = None
    all_day: bool = False
    location: str = ""
    description: str = ""
    tags: list[str] = field(default_factory=list)  # tags given by the source
    speaker: str = ""  # set by sources that label it, else by speakers.assign()
    affiliation: str = ""
    summary: str = ""  # one-line LLM summary of a long abstract
    # Filled in by the classifier:
    kind: str = "event"
    topics: list[str] = field(default_factory=list)
    relevance: float = 0.0
    reason: str = ""
    # Filled in by the pipeline:
    sources: list[str] = field(default_factory=list)
    first_seen: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["start"] = self.start.isoformat()
        d["end"] = self.end.isoformat() if self.end else None
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Event":
        d = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        d["start"] = datetime.fromisoformat(d["start"])
        d["end"] = datetime.fromisoformat(d["end"]) if d.get("end") else None
        return cls(**d)
