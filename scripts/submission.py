"""Used by .github/workflows/event-submission.yml: turn a "Suggest an event" issue into a
manual_events.toml entry.

    python3 scripts/submission.py <issue-number> < issue-body.md

Appends the event to manual_events.toml and prints a short summary for the pull request.
If the issue can't be read (no date or no time), prints what's wrong and exits 1; the
workflow posts that as a comment so the submitter can edit the issue, which reruns this.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aggregator.classify import detect_kind  # noqa: E402
from aggregator.sources._util import parse_date, parse_times  # noqa: E402

# Issue-form labels (.github/ISSUE_TEMPLATE/event.yml) -> our field names.
FIELDS = {
    "Event title": "title",
    "Date and time": "when",
    "Location": "where",
    "Host (department, college, or student organization)": "host",
    "Link to the event page": "url",
    "Description / abstract": "description",
    "Source": "source",
}
_DATES = re.compile(r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}/\d{2,4}|"
                    r"(?i:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s*(?:\d{4})?)")


def sections(body: str) -> dict:
    out, cur = {}, None
    for line in body.replace("\r\n", "\n").split("\n"):
        m = re.match(r"^###\s+(.*?)\s*$", line)
        if m:
            cur = FIELDS.get(m.group(1))
            if cur:
                out[cur] = []
        elif cur:
            out[cur].append(line)
    vals = {k: "\n".join(v).strip() for k, v in out.items()}
    return {k: ("" if v == "_No response_" else v) for k, v in vals.items()}


def times(when: str):
    """(start, end) hour/minute tuples; parse_times reads bare "1:00-2:00" as afternoon."""
    text = _DATES.sub(" ", when)  # a leading "2027-02-12" confuses the time parser
    return parse_times(re.sub(r"(?i)\bnoon\b", "12:00 PM", text))


def to_toml(ev: dict, number: int) -> str:
    q = lambda s: json.dumps(s, ensure_ascii=False)  # a JSON string is a valid TOML basic string
    lines = [f"\n# Submitted in issue #{number}", "[[event]]"]
    for key in ("title", "start", "end", "location", "unit", "url", "kind", "description"):
        if ev.get(key):
            v = ev[key]
            lines.append(f"{key} = {v.isoformat() if isinstance(v, datetime) else q(v)}")
    lines.append('tags = ["submitted"]')
    return "\n".join(lines) + "\n"


def parse(body: str) -> tuple[dict | None, str]:
    f = sections(body)
    if not f.get("title"):
        return None, "The event title is missing."
    d = parse_date(f.get("when", ""))
    if not d:
        return None, (f"I couldn't read a date in **{f.get('when') or '(empty)'}**. "
                      "Please edit the issue and write it like `2027-02-12 11:30–12:45`.")
    t = times(f.get("when", ""))
    if not t:
        return None, (f"I couldn't read a start time in **{f['when']}**. "
                      "Please edit the issue and write it like `2027-02-12 11:30–12:45`.")
    start = datetime(d.year, d.month, d.day, *t[0])
    end = datetime(d.year, d.month, d.day, *t[1]) if t[1] else start + timedelta(hours=1)
    ev = {"title": f["title"], "start": start, "end": end, "location": f.get("where", ""),
          "unit": f.get("host", ""), "url": f.get("url", ""), "kind": detect_kind(f["title"]),
          "description": f.get("description", "")}
    if ev["kind"] == "event":
        ev["kind"] = "seminar" if re.search(r"(?i)talk|lecture|colloquium", f["title"]) else "event"
    note = ("\n\nThe submitter says this host posts events regularly: consider adding their page as a source."
            if "[x]" in f.get("source", "").lower() else "")
    return ev, note


def main() -> int:
    number = int(sys.argv[1])
    ev, msg = parse(sys.stdin.read())
    if not ev:
        print(msg)
        return 1
    path = ROOT / "manual_events.toml"
    path.write_text(path.read_text().rstrip("\n") + "\n" + to_toml(ev, number))
    when = f"{ev['start']:%a %b} {ev['start'].day}, {ev['start']:%Y %H:%M}–{ev['end']:%H:%M}"
    print(f"Adds **{ev['title']}** ({when}, {ev['unit'] or 'no host given'}"
          f"{', ' + ev['location'] if ev['location'] else ''}) to `manual_events.toml`, as a *{ev['kind']}*."
          f"{msg}\n\nCloses #{number}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
