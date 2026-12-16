"""fetch → classify → dedupe → merge with archive → write outputs."""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import output
from . import digest, speakers, summaries
from .classify import TOPICS, LLMClassifier, classify
from .model import TZ, Event
from .sources import ADAPTERS

log = logging.getLogger(__name__)


def _norm_title(t: str) -> str:
    t = re.sub(r"^\s*\[[^\]]*\]\s*", "", t.lower())  # drop "[Seminar]" style prefixes
    t = re.sub(r"^(seminar|defense|proposal defense|webinar)\s*[:\-]\s*", "", t)
    return re.sub(r"[^a-z0-9]+", " ", t).strip()[:60]


def _speaker_key(e: Event) -> str:
    """One named person (not a panel), normalized; "" when there's nothing reliable to match on."""
    if not e.speaker or re.search(r",|\band\b|&", e.speaker):
        return ""
    return re.sub(r"[^a-z]+", " ", e.speaker.lower()).strip()


def dedupe(events: list[Event]) -> list[Event]:
    """Merge cross-listed copies of the same event: same normalized title on the same day, or the
    same speaker on the same day ("CS Seminar: Jian Pei" vs. the full talk title elsewhere)."""
    best: dict[int, Event] = {}
    index: dict[tuple, int] = {}
    for e in events:
        keys = [("t", _norm_title(e.title), e.start.date())]
        if _speaker_key(e):
            keys.append(("s", _speaker_key(e), e.start.date()))
        slot = next((index[k] for k in keys if k in index), None)
        cur = best.get(slot) if slot is not None else None
        if cur is None:
            slot = len(best)
            e.sources = sorted({*e.sources, e.source})
            best[slot] = e
        else:
            winner, other = (e, cur) if (e.relevance, len(e.description)) > (cur.relevance, len(cur.description)) else (cur, e)
            winner.sources = sorted({*cur.sources, *e.sources, e.source})
            merged = {*winner.topics, *other.topics}
            winner.topics = [t for t in TOPICS if t in merged]  # canonical order, so output is stable
            seen = [x for x in (cur.first_seen, e.first_seen) if x]
            winner.first_seen = min(seen) if seen else ""
            if not winner.speaker:
                winner.speaker, winner.affiliation = other.speaker, other.affiliation
            if not winner.summary:
                winner.summary = other.summary
            best[slot] = winner
        for k in keys:
            index.setdefault(k, slot)
    return list(best.values())


def _health(status: dict, path: Path, config: dict) -> list[dict]:
    """Count consecutive bad runs per source (and for the LLM) in state/health.json; anything bad
    for `alert_after_runs` runs in a row becomes an alert in status.json, which the GitHub
    "site health" workflow turns into an issue. One bad run is usually a site hiccup."""
    try:
        counts = json.loads(path.read_text()) if path.exists() else {}
    except ValueError:
        counts = {}
    problems = {name: s.get("error") or s.get("warning") for name, s in status["sources"].items()
                if not s.get("ok") or s.get("warning")}
    llm = status.get("llm")
    if llm and (llm.get("gave_up") or (llm.get("calls") and llm.get("errors") == llm.get("calls"))):
        problems["llm"] = f"LLM server unreachable or failing ({llm.get('model')})"
    counts = {name: counts.get(name, 0) + 1 for name in problems}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(counts, indent=1, sort_keys=True))
    after = config.get("site", {}).get("alert_after_runs", 2)
    return [{"what": name, "runs": n, "detail": problems[name]} for name, n in sorted(counts.items()) if n >= after]


def _load_previous(path: Path) -> list[Event]:
    if not path.exists():
        return []
    try:
        return [Event.from_dict(d) for d in json.loads(path.read_text())["events"]]
    except Exception as e:
        log.warning("could not read previous %s: %s", path, e)
        return []


def run(config: dict, root: Path, out_dir: Path, use_llm: bool = True, now: datetime | None = None) -> dict:
    now = now or datetime.now(TZ)
    out_dir.mkdir(parents=True, exist_ok=True)
    ccfg = config.get("classifier", {})
    status = {"generated": now.isoformat(), "sources": {}}

    fetched: list[Event] = []
    failed_sources: set[str] = set()
    for src in config.get("source", []):
        name, t0 = src["name"], time.monotonic()
        try:
            evs = ADAPTERS[src["type"]](src, now, root)
            fetched += evs
            status["sources"][name] = {"ok": True, "fetched": len(evs)}
            if not evs and src["type"] != "manual" and not src.get("allow_empty"):
                status["sources"][name]["warning"] = "returned 0 events"
        except Exception as e:
            log.error("source %s failed: %s", name, e)
            failed_sources.add(name)
            status["sources"][name] = {"ok": False, "error": str(e)[:300]}
        status["sources"][name]["seconds"] = round(time.monotonic() - t0, 1)

    llm = None
    llm_cfg = ccfg.get("llm", {})
    if use_llm and llm_cfg.get("enabled"):
        llm = LLMClassifier(llm_cfg, root / "state" / "llm_cache.json")
    kept = classify(fetched, ccfg, llm)
    for src_name, s in status["sources"].items():
        if s.get("ok"):
            s["kept"] = sum(1 for e in kept if e.source == src_name)

    # Merge with the previously published list: keep first_seen dates, keep the
    # archive of past events, and keep a failed source's events until it recovers.
    data_path = out_dir / "events.json"
    previous = {e.uid: e for e in _load_previous(data_path)}
    # On the very first build nothing is "new": backdate so the site's New badge stays meaningful.
    seen_now = now.isoformat() if previous else (now - timedelta(days=30)).isoformat()
    for e in kept:
        e.first_seen = previous[e.uid].first_seen if e.uid in previous and previous[e.uid].first_seen else seen_now
    new_uids = {e.uid for e in kept}
    archive_cutoff = now - timedelta(days=config.get("site", {}).get("archive_days", 365))
    carried = 0
    for uid, e in previous.items():
        if uid in new_uids:
            continue
        past = e.start < now - timedelta(days=1)
        if (past and e.start >= archive_cutoff) or (not past and e.source in failed_sources):
            kept.append(e)
            carried += 1
    status["carried_over"] = carried
    speakers.assign(kept, llm)
    summaries.assign(kept, llm)
    if llm:
        llm.save()
        status["llm"] = {"calls": llm.calls, "errors": llm.errors, "model": llm.model,
                         "gave_up": llm.down}

    status["alerts"] = _health(status, root / "state" / "health.json", config)

    events = sorted(dedupe(kept), key=lambda e: (e.start, e.title))
    status["total"] = len(events)
    status["upcoming"] = sum(1 for e in events if e.start >= now - timedelta(hours=3))

    site = config.get("site", {})
    title = site.get("title", "UH Computing & AI Events")
    meta = {
        "title": title,
        "generated": now.isoformat(),
        "timezone": str(TZ),
        "repo_url": site.get("repo_url", ""),
        "site_url": site.get("base_url", ""),
    }
    output.write_json(data_path, events, meta)
    recent = [e for e in events if e.start >= now - timedelta(days=30)]
    (out_dir / "events.ics").write_text(output.to_ics(recent, title, now), newline="")
    upcoming = [e for e in events if e.start >= now]
    newest = sorted(upcoming, key=lambda e: e.first_seen, reverse=True)[:60]
    (out_dir / "feed.xml").write_text(output.to_rss(newest, title, site.get("base_url", ""), now))
    (out_dir / "digest.html").write_text(digest.to_html(digest.build(events, now, site.get("base_url", ""))))
    (out_dir / "status.json").write_text(json.dumps(status, indent=1))
    return status
