"""Speaker names for seminars and defenses, shown under the title on the site.

Order of trust:
  1. The speaker a department page labels (sources set Event.speaker / .affiliation,
     often as one raw "Name, Affiliation" string): cleaned up here.
  2. For seminars/defenses without one: a few unambiguous text patterns.
  3. Otherwise, or when (1) can't be split cleanly, the LLM, if enabled.
     Its answer is only used if the name (and affiliation) literally appear in the event text.
A blank speaker shows nothing, so a miss costs a line on the page, never a wrong name.
"""

from __future__ import annotations

import re

from .model import Event

KINDS = ("seminar", "defense")

_HONORIFIC = re.compile(r"^(?:(?:dr|prof|professor|mr|mrs|ms)\.?\s+)+", re.I)
_DEGREE = re.compile(r"(?:,?\s*\b(?:ph\.?\s?d|m\.?d|m\.?s|mba)\.?)+\s*$", re.I)
# Words that mark a job title rather than a place: "Bernard T. Ferrari Professor at ...".
_JOB = re.compile(
    r"(?i)\b(professor|chair|dean|director|lecturer|fellow|ph\.?\s?d|candidate|student|researcher|"
    r"scientist|head|president|officer|manager|postdoc\w*|emerit\w*|founder|ceo|cto|vp|instructor)\b")
_ORG = re.compile(
    r"(?i)\b(universit\w*|institute|college|school|cent(?:er|re)|lab\w*|department|hospital|"
    r"inc|corp\w*|company|foundation|agency|nasa|ibm|google|microsoft|amazon|meta|nvidia)\b")

# Free-text patterns (UH calendar): each yields (name, affiliation or "").
_PATTERNS = [
    # "...Doctor of Philosophy Somaia Alhazmi will defend": the name must not start with the degree.
    re.compile(r"\b(?!(?:Philosophy|Science|Engineering|Arts|Doctor|Master)\b)"
               r"([A-Z][\w.'’-]+(?:\s+[A-Z][\w.'’-]+){1,4})\s+will\s+(?:publicly\s+)?defend\b"),
    re.compile(r"\bSpeakers?:?\s+((?:Dr\.\s+|Prof\.\s+)?[A-Z][\w.'’-]+(?:\s+[A-Z][\w.'’-]+){1,4})"
               # The calendar flattens its layout: the affiliation runs into "Abstract", "Bio", ...
               r"(?:,\s*([^.\n]{3,80}?)(?=\s+(?:Abstract|Title|Bio|Biography|Host|Location|Date|Time|Room)\b"
               r"|\s*[.\n]|\s*$))?"),
]


def clean_name(s: str) -> str:
    s = " ".join(s.split()).strip(" ,;:-–")
    s = _DEGREE.sub("", _HONORIFIC.sub("", s)).strip(" ,")
    return s


def looks_like_name(s: str) -> bool:
    """One person ("Di (Andy) Ai", "Hongyi \"Michael\" Wu") or a list of people (a panel)."""
    if not s or len(s) > 160 or re.search(r"\d", s) or _JOB.search(s) or _ORG.search(s):
        return False
    people = [p.strip() for p in re.split(r",|\band\b|&", s) if p.strip()]
    return all(1 <= len(p.split()) <= 5 and p[0].isupper() for p in people)


def clean_affiliation(s: str) -> str:
    """Institution only: drop job titles and a leading "Department of X," before the institution."""
    raw = [p.strip() for p in " ".join(s.split()).strip(" ,;:-–/").split(",")]
    # "Associate Professor of Operations, Business Analytics, and IS at the University of Cincinnati":
    # an "at <institution>" wins over everything before it. ("University of Texas at Austin" is kept.)
    for i, p in enumerate(raw):
        tail = p.rsplit(" at ", 1)[1] if " at " in p else ""
        if tail and _ORG.search(tail):
            raw = [re.sub(r"^the\s+", "", tail, flags=re.I)] + raw[i + 1:]
            break
    parts = []
    for p in raw:
        p = p.strip()
        if p and _JOB.search(p):  # "Associate Professor" -> drop; "Ferrari Professor at the X School" -> "X School"
            p = re.sub(r"^the\s+", "", p.rsplit(" at ", 1)[1], flags=re.I) if " at " in p else ""
            p = "" if _JOB.search(p) else p
        if p:
            parts.append(p)
    if len(parts) > 1 and re.match(r"(?i)(department|dept\.?|school|division|program) of\b", parts[0]):
        parts.pop(0)
    return ", ".join(parts)


def split_speaker(raw: str) -> tuple[str, str]:
    """ "Name, Affiliation" / "Name / Affiliation" -> (name, affiliation). Panels stay whole."""
    raw = " ".join(raw.split())
    if "/" in raw:  # "Name / Affiliation" (table cells), "Dr. Xiangdong Lyu/UT Health" (CNRCS)
        name, _, affil = raw.partition("/")
        return name, affil
    if re.search(r"\band\b|&", raw) and not _ORG.search(raw):
        return raw, ""
    name, _, affil = raw.partition(",")
    return name, affil


def from_text(ev: Event) -> tuple[str, str]:
    for rx in _PATTERNS:
        m = rx.search(f"{ev.title}\n{ev.description}")
        if m:
            name = clean_name(m.group(1))
            if looks_like_name(name):
                affil = m.group(2) if m.lastindex and m.lastindex >= 2 and m.group(2) else ""
                return name, clean_affiliation(affil)
    return "", ""


def _in_text(s: str, ev: Event) -> bool:
    hay = " ".join(f"{ev.title} {ev.description}".split()).casefold()
    return s.casefold() in hay


def verified(answer: dict | None, ev: Event) -> tuple[str, str]:
    """Accept an LLM answer only if what it returns is written in the event itself."""
    if not answer:
        return "", ""
    name = clean_name(str(answer.get("speaker") or ""))
    people = [p.strip() for p in re.split(r",|\band\b|&", name) if p.strip()]
    if not (looks_like_name(name) and all(_in_text(p, ev) for p in people)):
        return "", ""
    affil = clean_affiliation(str(answer.get("affiliation") or ""))
    return name, affil if affil and _in_text(affil, ev) else ""


def assign(events: list[Event], llm=None) -> None:
    for ev in events:
        name, affil = ev.speaker, ev.affiliation
        if name:  # labelled by the source
            if not affil:
                name, affil = split_speaker(name)
            name, affil = clean_name(name), clean_affiliation(affil)
            if not looks_like_name(name) or (ev.affiliation and not affil):
                if llm:
                    n, a = verified(llm.extract_speaker(ev), ev)
                    name, affil = (n, a) if n else (name, affil)
                if not looks_like_name(name):
                    name, affil = "", ""
        elif ev.kind in KINDS:
            name, affil = from_text(ev)
            if not name and llm:
                name, affil = verified(llm.extract_speaker(ev), ev)
        ev.speaker, ev.affiliation = name, affil
