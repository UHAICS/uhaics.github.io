"""Parsers for individual department seminar pages.

Each parse_* function takes the page HTML, the source config and `now`, and
returns Events. Default times and rooms come from the config, because these
pages usually state them once at the top ("Fridays, 2–3 PM in PGH 648").
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from pathlib import Path

from ..http import get
from ..model import Event
from ._util import MONTH_RX, in_window, lines, make_event, parse_date, parse_times, text


def _defaults(cfg: dict):
    return parse_times(cfg["default_time"]) if cfg.get("default_time") else None


def _abs(url: str, base: str) -> str:
    url = html.unescape(url)
    if url.startswith("http"):
        return url
    if url.startswith("/"):
        return re.match(r"https?://[^/]+", base).group(0) + url
    return base.rsplit("/", 1)[0] + "/" + url


def _year_hint(page: str, now: datetime | None) -> int:
    m = re.search(r"(?:Fall|Spring|Summer)\s+(\d{4})", page)
    return int(m.group(1)) if m else (now or datetime.now()).year


def _is_placeholder(s: str) -> bool:
    return not s or re.fullmatch(r"(?i)(tba|tbd|n/a|reserved|open|no seminar|spring break|thanksgiving.*|holiday.*)", s.strip()) is not None


# --- NSM Computer Science: www.uh.edu/nsm/computer-science/events/seminars/ -------------------
def parse_cs_seminars(page: str, cfg: dict, now=None) -> list[Event]:
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if len(cells) < 2:
            continue
        when = lines(cells[0])
        d = parse_date(" ".join(when))
        if not d:
            continue
        a = re.search(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', cells[1], re.S)
        info = lines(cells[1])
        series = info[0] if info else "Seminar"
        title = text(a.group(2)) if a else (info[1] if len(info) > 1 else series)
        speaker = next((x for x in info if x not in (series, title)), "")
        if _is_placeholder(title) or title.lower() == "title tbd":
            title = f"{series}: {speaker.split(',')[0]}" if speaker else series
        room = when[-1] if len(when) >= 4 else ""
        out.append(make_event(
            cfg, title=title, d=d, times=parse_times(" ".join(when)), default_times=_defaults(cfg),
            url=_abs(a.group(1), cfg["url"]) if a else "", location=room,
            description=f"{series}. Speaker: {speaker}" if speaker else series, key=speaker or title,
            speaker=speaker))
    return [e for e in out if in_window(e, cfg, now)]


# --- NSM Physics colloquium: <li>MM/DD/YY <ul><li>Speaker, Affil<br><em>Title</em></li>... ------
def parse_physics_colloquium(page: str, cfg: dict, now=None) -> list[Event]:
    out = []
    for m in re.finditer(r"<li>\s*(\d{1,2}/\d{1,2}/\d{2,4})(.*?)<ul>(.*?)</ul>", page, re.S):
        d = parse_date(m.group(1))
        items = re.findall(r"<li>(.*?)</li>", m.group(3), re.S)
        if not d or not items:
            continue
        first = items[0]
        who = text(re.sub(r"<em>.*?</em>", "", first, flags=re.S))
        topic = re.search(r"<em>(.*?)</em>", first, re.S)
        topic = text(topic.group(1)) if topic else ""
        if _is_placeholder(who):
            continue
        host = next((text(i).replace("Host:", "").strip() for i in items if "Host:" in i), "")
        title = topic or f"Physics Colloquium: {who.split(',')[0]}"
        desc = f"Physics Colloquium. Speaker: {who}" + (f". Host: {host}" if host else "")
        out.append(make_event(cfg, title=title, d=d, default_times=_defaults(cfg), description=desc,
                              key=who.split(",")[0], speaker=who))
    return [e for e in out if in_window(e, cfg, now)]


# --- Generic seminar table: columns configurable (Biology, EAS, CNRCS) ---------------------------
def _year_for(d_text: str, page: str, now) -> int:
    """Year for dates like 'Sept. 9': from the page's 'Fall 2026' / 'Spring 2027' heading."""
    m = re.search(r"(Fall|Spring|Summer)\s+(\d{4})", page)
    if not m:
        return (now or datetime.now()).year
    year = int(m.group(2))
    mm = re.match(rf"\s*({MONTH_RX})", d_text, re.I)
    if mm and m.group(1) == "Fall" and re.match(r"(?i)jan|feb|mar|apr|may|jun|jul", mm.group(1)):
        year += 1
    return year


def parse_seminar_table(page: str, cfg: dict, now=None) -> list[Event]:
    series = cfg.get("series", "Seminar")
    columns = cfg.get("columns", ["date", "speaker", "title", "host"])
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        raw = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if len(raw) < 2:
            continue
        c = {name: " / ".join(lines(cell)) for name, cell in zip(columns, raw)}
        d = parse_date(c.get("date", ""), _year_for(c.get("date", ""), page, now))
        speaker = c.get("speaker", "")
        if c.get("affiliation"):
            speaker = f"{speaker} / {c['affiliation']}"
        topic = text(raw[columns.index("title")]) if "title" in columns and columns.index("title") < len(raw) else ""
        if not d or _is_placeholder(speaker) or "no seminar" in " ".join(c.values()).lower():
            continue
        name = speaker.split(" / ")[0]
        title = topic.rstrip(".") if not _is_placeholder(topic) else f"{series}: {name}"
        desc = f"{series}. Speaker: {speaker.replace(' / ', ', ')}"
        if c.get("host"):
            desc += f". Host: {c['host']}"
        out.append(make_event(cfg, title=title, d=d, default_times=_defaults(cfg), description=desc, key=name,
                              speaker=speaker))
    return [e for e in out if in_window(e, cfg, now)]


# --- Cullen department sites (BME, ME, ISE, Materials, ECE, CEE): Drupal "views" tables ----------
def parse_cullen_dept(page: str, cfg: dict, now=None) -> list[Event]:
    series = cfg.get("series", "Seminar")
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        m = re.search(r"(\d{1,2}/\d{1,2}/\d{4})\s*-\s*(\d{1,2}:\d\d\s*[ap]m)", row, re.I)
        cell = re.search(r'class="views-field views-field-title[^"]*">(.*?)</td>', row, re.S)
        if not (m and cell):
            continue
        a = re.search(r'<a href="([^"]+)"[^>]*>(.*?)</a>', cell.group(1), re.S)
        topic = text(a.group(2)) if a else text(cell.group(1))
        sp = re.search(r'class="[^"]*views-field-field-[a-z-]*speaker[^"]*">(.*?)</td>', row, re.S)
        speaker = text(sp.group(1)) if sp else ""
        title = topic if not _is_placeholder(topic) else f"{series}: {speaker}"
        if _is_placeholder(title):
            continue
        out.append(make_event(
            cfg, title=title, d=parse_date(m.group(1)), times=parse_times(m.group(2)),
            default_times=_defaults(cfg), url=_abs(a.group(1), cfg["url"]) if a else "",
            description=f"{series}. Speaker: {speaker}" if speaker else series, key=speaker or topic,
            speaker=speaker))
    return [e for e in out if in_window(e, cfg, now)]


# --- Dated text: paragraphs or lines starting with a date (ETI, Honors Lyceum) --------------------
_DATE_START = re.compile(rf"^(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day,?\s*)?({MONTH_RX})\s*\d{{1,2}}(?:st|nd|rd|th)?,?\s*\d{{4}}", re.I)


def parse_dated_text(page: str, cfg: dict, now=None) -> list[Event]:
    series = cfg.get("series", "Seminar")
    ls = lines(page)
    if cfg.get("start_marker"):
        ls = ls[next((i for i, x in enumerate(ls) if cfg["start_marker"] in x), 0):]
    blocks: list[list[str]] = []
    for x in ls:
        if _DATE_START.match(x):
            blocks.append([x])
        elif blocks:
            blocks[-1].append(x)
    out = []
    for b in blocks:
        head = b[0]
        d = parse_date(head)
        rest = _DATE_START.sub("", head).strip(" :–-")
        body = b[1:8]
        quoted = next((re.sub(r"^[“\"]|[”\"]$", "", x) for x in body if re.match(r"^[“\"]", x)), "")
        speaker = next((x for x in body if re.search(r"Ph\.?D|^Dr\.|^Prof", x)), "")
        title = quoted or rest or (f"{series}: {speaker.split(',')[0]}" if speaker else "")
        if not d or _is_placeholder(title):
            continue
        label = next((x for x in body[:1] if x != speaker and not quoted.startswith(x)), "")
        desc = series + (f" ({label})" if label and label != quoted else "") + (f". Speaker: {speaker}" if speaker else "")
        out.append(make_event(cfg, title=title, d=d, default_times=_defaults(cfg), description=desc,
                              key=speaker or title, speaker=speaker))
    return [e for e in out if in_window(e, cfg, now)]


# --- HDCS Foresight certificate: "Virtual*: October 6 – Nov 3, 2026, Tuesdays 9:00 AM – 12:30 PM" --
def parse_foresight(page: str, cfg: dict, now=None) -> list[Event]:
    out = []
    rng = re.compile(rf"^(Virtual|In-person)\*?:\s*({MONTH_RX})\s*(\d{{1,2}})\s*[–-]\s*(?:({MONTH_RX})\s*)?(\d{{1,2}}),\s*(\d{{4}})(.*)$", re.I)
    for x in lines(page):
        m = rng.match(x)
        if not m:
            continue
        mode, m1, d1, m2, d2, yr, tail = m.groups()
        start = parse_date(f"{m1} {d1}, {yr}")
        end = parse_date(f"{m2 or m1} {d2}, {yr}")
        if not (start and end):
            continue
        if end < start:
            start = start.replace(year=start.year - 1)
        mode = "Virtual" if mode.lower() == "virtual" else "In-person"
        ev = make_event(cfg, title=f"Professional Certificate in Foresight ({mode})", d=start,
                        location="Zoom" if mode == "Virtual" else tail.strip(" ,").split(",")[0],
                        description=f"HDCS foresight certificate seminar, {x.split(':', 1)[1].strip()}",
                        kind="workshop", key=mode)
        ev.end = datetime(end.year, end.month, end.day, tzinfo=ev.start.tzinfo)
        out.append(ev)
    return [e for e in out if in_window(e, cfg, now)]


# --- Math colloquium (www.math.uh.edu/colloquium/): abstract links carry the full date ---------
def parse_math_colloquium(page: str, cfg: dict, now=None) -> list[Event]:
    out = []
    year = _year_hint(page, now)
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if len(cells) < 3:
            continue
        link = re.search(r'href="(talk\.php\?file=(\d{4})\.(\d\d)\.(\d\d)\.php)"', cells[2])
        d = parse_date(f"{link.group(2)}-{link.group(3)}-{link.group(4)}") if link else parse_date(text(cells[0]), year)
        if not d:
            continue
        b = re.search(r"<b>(.*?)</b>", cells[2], re.S)
        speaker = text(b.group(1)) if b else ""
        topic = re.search(r"<i>(.*?)</i>", cells[2], re.S)
        topic = text(topic.group(1)) if topic else ""
        if not speaker or _is_placeholder(speaker):
            continue
        affil = next((x for x in lines(cells[2]) if x not in (speaker, topic) and "[abstract]" not in x), "")
        title = topic if not _is_placeholder(topic) else f"Math Colloquium: {speaker}"
        url = _abs(link.group(1), cfg["url"]) if link else cfg["url"]
        out.append(make_event(cfg, title=title, d=d, default_times=_defaults(cfg), url=url,
                              description=f"Mathematics Colloquium. Speaker: {speaker}, {affil}".rstrip(", "),
                              key=speaker, speaker=speaker, affiliation=affil))
    return [e for e in out if in_window(e, cfg, now)]


# --- Data-Enabled Science & Networks seminar (uh-data-enabled-science.github.io/seminar/) -----
def parse_des_seminar(page: str, cfg: dict, now=None) -> list[Event]:
    out = []
    for card in re.findall(r'<article class="talk-card">(.*?)</article>', page, re.S):
        def cls(name):
            m = re.search(rf'class="[^"]*\b{name}\b[^"]*">(.*?)</(?:span|h4|div)>', card, re.S)
            return text(m.group(1)) if m else ""
        d = parse_date(cls("date-main"))
        title, speaker = cls("talk-title"), cls("speaker-name")
        if not d or (_is_placeholder(title) and _is_placeholder(speaker)):
            continue
        abstract = re.search(r'class="abstract-content">(.*?)</div>', card, re.S)
        abstract = text(abstract.group(1)) if abstract else ""
        badge = cls("badge")
        series = badge or "Data-Enabled Science Seminar"
        if _is_placeholder(title):
            title = f"{series}: {speaker}"
        desc = f"{series}. Speaker: {speaker}" + (f", {cls('speaker-affil')}" if cls("speaker-affil") else "")
        if abstract:
            desc += f"\n\n{abstract}"
        out.append(make_event(cfg, title=title, d=d, times=parse_times(cls("date-time")),
                              default_times=_defaults(cfg), location=cls("location"),
                              description=desc, key=speaker, speaker=speaker,
                              affiliation=cls("speaker-affil")))
    return [e for e in out if in_window(e, cfg, now)]


# --- Statistics seminar (Google Sites): plain text blocks starting with a date line -------------
def parse_stats_seminar(page: str, cfg: dict, now=None) -> list[Event]:
    body = "\n".join(lines(page))
    # Google Sites splits "September 18, 2026" across spans: rejoin.
    body = re.sub(rf"(?im)^({MONTH_RX})\s*\n\s*(\d{{1,2}})\s*\n\s*,\s*(\d{{4}})", r"\1 \2, \3", body)
    date_line = re.compile(rf"(?im)^((?:{MONTH_RX})\s+\d{{1,2}},\s*\d{{4}}.*)$")
    parts = date_line.split(body)
    out = []
    for i in range(1, len(parts) - 1, 2):
        head, block = parts[i], parts[i + 1]
        d = parse_date(head)
        if not d:
            continue
        blines = [x for x in block.split("\n") if x.strip()]
        times = None
        if m := re.search(r"Time:\s*\n?\s*([^\n]+)", block):
            times = parse_times(m.group(1))
        tm = re.search(r"Title:\s*\n?(.*?)(?:\n\s*Abstract:|$)", block, re.S)
        topic = " ".join(tm.group(1).split()) if tm else ""
        am = re.search(r"Abstract:\s*\n?(.*)", block, re.S)
        abstract = " ".join(am.group(1).split()) if am else ""
        abstract = re.split(r"\b(?:Google Sites|Report abuse)\b", abstract)[0].strip()
        speaker = next((x for x in blines if not re.match(r"(?i)time:|\d|.*(colloquium|seminar)$", x)), "")
        series = next((x for x in blines[:3] if re.search(r"(?i)(colloquium|seminar)$", x)), "Statistics Seminar")
        if _is_placeholder(speaker):
            continue
        title = topic or f"{series}: {speaker}"
        desc = f"{series}. Speaker: {speaker}" + (f"\n\n{abstract}" if abstract else "")
        out.append(make_event(cfg, title=title, d=d, times=times, default_times=_defaults(cfg),
                              description=desc, key=speaker, speaker=speaker))
    return [e for e in out if in_window(e, cfg, now)]


# --- Bauer Finance seminars: per-semester tables of date | guest | college --------------------
def parse_bauer_finance(page: str, cfg: dict, now=None) -> list[Event]:
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        cells = [text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < 2:
            continue
        d = parse_date(cells[0])
        if not d or _is_placeholder(cells[1]):
            continue
        topic = cells[3] if len(cells) > 3 and not _is_placeholder(cells[3]) else ""
        college = cells[2] if len(cells) > 2 else ""
        title = topic or f"Finance Seminar: {cells[1]}" + (f" ({college})" if college else "")
        out.append(make_event(cfg, title=title, d=d, default_times=_defaults(cfg),
                              description=f"Bauer Finance Seminar. Speaker: {cells[1]}, {college}".rstrip(", "),
                              key=cells[1], speaker=cells[1], affiliation=college))
    return [e for e in out if in_window(e, cfg, now)]


PARSERS = {
    "cs_seminars": parse_cs_seminars,
    "physics_colloquium": parse_physics_colloquium,
    "seminar_table": parse_seminar_table,
    "math_colloquium": parse_math_colloquium,
    "des_seminar": parse_des_seminar,
    "stats_seminar": parse_stats_seminar,
    "bauer_finance": parse_bauer_finance,
    "cullen_dept": parse_cullen_dept,
    "dated_text": parse_dated_text,
    "foresight": parse_foresight,
}


def fetch(cfg: dict, now: datetime, root: Path) -> list[Event]:
    return PARSERS[cfg["parser"]](get(cfg["url"]), cfg, now)
