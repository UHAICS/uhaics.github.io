"""How good is the relevance filter? Measured against hand labels.

    python -m aggregator sample [--rejected 60]   # fetch all sources, write eval/events.jsonl + eval/labels.csv
    (fill in the "label" column of eval/labels.csv: y = belongs on the site, n = doesn't)
    python -m aggregator eval [--no-llm]          # precision / recall of rules-only and rules+LLM

The sample is stratified by the rules' score, because almost everything on the UH calendar is
irrelevant: all events the rules keep, a random 100 of the borderline ones (the LLM's job) and
60 of the rejected ones. Each labelled event is weighted by how many events of its stratum it
stands for, so precision and recall estimate the whole fetch, not the sample.
Re-run `eval` after changing rules, prompts or the model; labels are keyed by uid, so they stay.
"""

from __future__ import annotations

import copy
import csv
import json
import random
from datetime import datetime
from pathlib import Path

from .classify import LLMClassifier, classify, rule_score
from .model import TZ, Event
from .sources import ADAPTERS

FIELDS = ["uid", "label", "stratum", "title", "unit", "start", "description"]


def _stratum(ev: Event, ccfg: dict) -> str:
    score, _ = rule_score(ev, ccfg)
    if score >= ccfg.get("include_threshold", 0.5):
        return "kept"
    return "borderline" if score >= ccfg.get("llm_lower_bound", 0.25) else "rejected"


def sample(config: dict, root: Path, out: Path, rejected: int = 60, borderline: int = 100, seed: int = 1) -> dict:
    ccfg = config.get("classifier", {})
    events: dict[str, Event] = {}
    for src in config.get("source", []):
        if src["type"] == "manual":
            continue
        try:
            for e in ADAPTERS[src["type"]](src, datetime.now(TZ), root):
                events.setdefault(e.uid, e)
        except Exception as e:  # a broken source just isn't in this sample
            print(f"skipping {src['name']}: {e}")
    strata: dict[str, list[Event]] = {"kept": [], "borderline": [], "rejected": []}
    for e in events.values():
        strata[_stratum(e, ccfg)].append(e)
    rng = random.Random(seed)
    take = {"kept": len(strata["kept"]), "borderline": borderline, "rejected": rejected}
    chosen = [e for k, evs in strata.items() for e in rng.sample(evs, min(take[k], len(evs)))]

    out.mkdir(parents=True, exist_ok=True)
    old = _labels(out / "labels.csv")  # keep labels already given
    sizes = {k: len(v) for k, v in strata.items()}
    with (out / "events.jsonl").open("w") as f:
        f.write(json.dumps({"_strata": sizes}) + "\n")
        for e in chosen:
            f.write(json.dumps(e.to_dict(), ensure_ascii=False) + "\n")
    with (out / "labels.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        for e in sorted(chosen, key=lambda e: (_stratum(e, ccfg), e.start)):
            w.writerow({"uid": e.uid, "label": old.get(e.uid, ""), "stratum": _stratum(e, ccfg),
                        "title": e.title, "unit": e.unit, "start": e.start.date().isoformat(),
                        "description": " ".join(e.description.split())[:300]})
    return {"strata": sizes, "sampled": len(chosen)}


def _rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def _labels(path: Path) -> dict[str, str]:
    return {r["uid"]: r["label"].strip().lower()[:1] for r in _rows(path) if r.get("label", "").strip()}


def _score(events: list[Event], labels: dict[str, str], kept: set[str], weight: dict[str, float]) -> dict:
    """Each labelled event stands for weight[uid] events of its stratum (population / labelled),
    so precision and recall estimate the whole fetch, not just the sample."""
    w = lambda evs: sum(weight[e.uid] for e in evs)
    tp = [e for e in events if labels[e.uid] == "y" and e.uid in kept]
    fp = [e for e in events if labels[e.uid] == "n" and e.uid in kept]
    fn = [e for e in events if labels[e.uid] == "y" and e.uid not in kept]
    precision = w(tp) / (w(tp) + w(fp)) if tp or fp else 0.0
    recall = w(tp) / (w(tp) + w(fn)) if tp or fn else 0.0
    return {"precision": round(precision, 3), "recall": round(recall, 3),
            "kept_wrongly": [e.title for e in fp], "missed": [e.title for e in fn],
            "missed_estimated_overall": round(w(fn), 1)}


def evaluate(config: dict, root: Path, out: Path, use_llm: bool = True) -> dict:
    ccfg = config.get("classifier", {})
    lines = (out / "events.jsonl").read_text().splitlines()
    meta = json.loads(lines[0])
    labels = _labels(out / "labels.csv")
    sampled_from = {r["uid"]: r.get("stratum", "") for r in _rows(out / "labels.csv")}
    events = [e for e in (Event.from_dict(json.loads(x)) for x in lines[1:]) if labels.get(e.uid) in ("y", "n")]
    if not events:
        return {"error": "no labels yet: fill in the label column (y/n) of eval/labels.csv"}
    # The stratum is the one at sampling time, so changing the rules doesn't change the weights.
    labelled = {k: sum(1 for e in events if sampled_from.get(e.uid) == k) for k in meta["_strata"]}
    weight = {e.uid: meta["_strata"][sampled_from[e.uid]] / labelled[sampled_from[e.uid]] for e in events}
    result = {"labelled": labelled, "relevant": sum(1 for e in events if labels[e.uid] == "y"),
              "fetched": meta["_strata"]}
    runs = {"rules": None}
    if use_llm and ccfg.get("llm", {}).get("enabled"):
        runs["rules+llm"] = LLMClassifier(ccfg["llm"], root / "state" / "llm_cache.json")
    for name, llm in runs.items():
        kept = {e.uid for e in classify(copy.deepcopy(events), ccfg, llm)}
        result[name] = _score(events, labels, kept, weight)
        if llm:
            llm.save()
            result[name]["llm_errors"] = llm.errors
    return result
