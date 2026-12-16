# UH Computing & AI Events

A listing of seminars, thesis defenses, workshops and student events on computing
and artificial intelligence at the University of Houston, published on GitHub Pages.

```
babylon (cron, every 6 h)                       GitHub
┌──────────────────────────────────────────┐   ┌───────────────────────────┐
│ scripts/publish.sh                        │   │ main branch               │
│   python -m aggregator run                │   │   docs/        ← Pages    │
│     fetch    sources (config.toml)        │──▶│   docs/data/events.json   │
│     classify rules + optional LLM         │   │   docs/data/events.ics    │
│     dedupe, merge with archive            │   │   docs/data/feed.xml      │
│     write    docs/data/*                  │   │   docs/data/status.json   │
│   git commit + push (only if changed)     │   └───────────────────────────┘
└──────────────────────────────────────────┘
```

The site (`docs/index.html`, `app.js`, `style.css`) is static: it reads
`data/events.json` and offers search, filters by type and topic, past/upcoming,
a subscribable calendar (`events.ics`) and an RSS feed of newly announced events.

Python ≥ 3.11 with the standard library only, or Python 3.10 plus `tomli` (`python3 -m pip install --user tomli`), which babylon needs.

## Sources

| Source | What it covers | How |
|---|---|---|
| `uh-calendar` | The UH-wide public calendar: CS (seminars, defenses, showcases), UIT AI Events & Training, HPE Data Science Institute, Research, Honors College, Provost, innovation, … (≈150 units) | JSON API behind the calendar widget on uh.edu: `api.calendar.moderncampus.net/pubcalendar/<id>/events` |
| `cullen-engineering` | All Cullen College of Engineering departments: ECE, Engineering Technology (computer engineering tech), IST, … | Parses the table at `egr.uh.edu/events` |
| `ece-speaker-series` | ECE Speaker Series (not in the Cullen table) | Parses `ece.uh.edu/research/ece-speaker-series`; its `<time>` values say `Z` but are local time |
| `bauer-disc-seminars` | Bauer Decision & Information Sciences research seminars (MIS, analytics, operations) | Parses the table at `bauer.uh.edu/departments/disc/seminars/` |
| `cs-seminars` | CS seminar list (cross-listed with the UH calendar; merged) | `page` / `cs_seminars` |
| `math-colloquium` | Math Colloquium (`math.uh.edu/colloquium`) | `page` / `math_colloquium` |
| `math-data-enabled-science` | Data-Enabled Science & Networks Seminar | `page` / `des_seminar` |
| `math-statistics-seminar` | Statistics Seminar (Google Sites) | `page` / `stats_seminar` |
| `physics-colloquium` | Physics Colloquium | `page` / `physics_colloquium` |
| `cnrcs-seminars` | Center for Nuclear Receptors & Cell Signaling | `page` / `seminar_table` |
| `chemistry-seminars` | Chemistry seminars | `ics`: the Google Calendar embedded on the department page |
| `economics-seminars` | Economics workshops | `ics`: the Google Calendar embedded on the department page |
| `bauer-finance-seminars` | Bauer Finance seminars (speaker + college only) | `page` / `bauer_finance` |
| `biology-seminars`, `eas-seminars` | Biology & Biochemistry; Earth & Atmospheric Sciences | `page` / `seminar_table` (configurable `columns`) |
| `bme-`, `me-`, `ise-`, `materials-`, `ece-seminars`, `cee-beyer-lecture` | Cullen department sites (same Drupal layout) | `page` / `cullen_dept` |
| `ist-seminars` | Information Science Technology | `ece_speakers` (same layout as the ECE Speaker Series) |
| `bauer-marketing-seminars` | Bauer Marketing Research Seminars | `bauer_disc` (same layout as DISC) |
| `eti-seminars` | Energy Transition Institute "Energy in Action" | `page` / `dated_text` |
| `honors-lyceum` | Honors College Lyceum Lecture Series | `page` / `dated_text` |
| `hdcs-foresight` | HDCS Professional Certificate in Foresight sessions | `page` / `foresight` |
| `manual` | Anything without a feed | `manual_events.toml` |

Notes from the source survey (Dec 2026):

- The CS department's old Google Calendar ICS stopped being updated in April 2025;
  CS now posts to the UH calendar under category `NSM - CS`, which this reads.
- ECE's old seminars page (`ece.uh.edu/research/seminars`) and the nano speaker series are stale;
  current ECE talks are on the **ECE Speaker Series** page, which is read separately.
- **Bauer College of Business**: the DISC seminar page is read directly. Bauer's general calendar
  requires login and its events pages are rendered client-side; some Bauer events appear in the UH
  calendar, others need `manual_events.toml`. DISC talks with a "TBA" topic are held back (or sent
  to the LLM) until the topic is posted.
- The UH Newsroom RSS (`uh.edu/news-events/rss.xml`) is currently empty, so news isn't aggregated yet.

The Math department's seminar page is a hub: the colloquium, Data-Enabled Science and Statistics
seminars are read from the sites it links to. Its Scientific Computing Seminar link
(`math.uh.edu/~pan/Seminar/seminar/`) is broken (404). The other math seminars (analysis, PDE,
dynamics, complex geometry) aren't read.

Adding a page: if it embeds a Google Calendar, use `type = "ics"` with the calendar's
`.../ical/<id>/public/basic.ics` URL. Otherwise add a `parse_*` function to
`aggregator/sources/pages.py` (helpers for dates/times are in `_util.py`), and set
`default_time` / `location` from the page's "Fridays 2–3 PM in …" line.

Covered without a separate source: the College of Education calendar (`uh.edu/education/calendar-coe/`)
embeds the UH calendar (category `COE - College of Education`). Not read: `uh.edu/education/about/comm-events/`
(news/social links, no event listing), `uhcode.red` (CodeRED hackathon; no upcoming date posted),
and CougarCS (excluded at the maintainers' request).

Several pages say "(no upcoming seminar)" between terms; those sources set `allow_empty = true`
so they don't trigger health alerts.

## Classification

`aggregator/classify.py` scores each event:

- **trusted units** (`NSM - CS`, `UIT - AI Events & Training`, `DOR - HPE DSI`): kept unless excluded
- AI terms in the title → kept; computing terms in the title → kept
- AI/computing terms only in the description → *borderline*
- events from **review units** (Honors, Research, innovation, Graduate School, …) or with
  "Bauer", "Honors", "Hackathon" … in the title → *borderline* even without keywords
- `exclude_title_patterns` (commencement, …) → dropped

With rules only, borderline items are dropped. With the LLM enabled, borderline items are
sent to an OpenAI-compatible endpoint, which decides whether they're relevant and assigns topics.
Judgements are cached in `state/llm_cache.json`, so each event is only sent once.

```toml
[classifier.llm]
enabled = true
base_url = "http://shiraz2.cs.uh.edu:8000/v1"   # any OpenAI-compatible server (vLLM, Ollama, llama.cpp)
model = "qwen3.6-35b-a3b"
api_key_env = "OPENAI_API_KEY"                  # env var holding the bearer token
mode = "borderline"                             # or "all" to also re-tag topics of kept events
extra_body = { chat_template_kwargs = { enable_thinking = false } }   # extra request fields
```

Without the key (e.g. on a laptop), calls fail and those events fall back to the rules; use
`--no-llm` to skip the calls entirely.

## Speakers

Seminars and defenses show "Name · Affiliation" under the title (`speaker` / `affiliation` in
`events.json`), set in `aggregator/speakers.py`:

1. **Labelled by the source** (department seminar pages): cleaned up, meaning "Dr." removed,
   name and affiliation split, and job titles and "Department of X," dropped.
2. **Free text** (UH calendar): "*Name* will defend …" and "Speaker *Name*, *Affiliation*" patterns.
3. **LLM**, when enabled, for what's left or can't be split cleanly. Its answer is used only if the
   name, and the affiliation, appear word for word in the event text, so it can't invent either.

A blank speaker shows nothing on the page.

## Running

```bash
python3 -m aggregator run            # writes docs/data/
python3 -m aggregator run --no-llm   # rules only
python3 -m unittest discover -s tests -t .
python3 -m http.server -d docs 8000  # preview at http://localhost:8000
```

Exit code 2 means at least one source failed or returned nothing. Outputs are still written,
and a failed source's upcoming events are carried over from the previous run, so the site never empties.

## Deployment (current setup)

- **Site:** https://uhaics.github.io/, GitHub Pages from `main` / `docs` of `UHAICS/uhaics.github.io`.
- **Updater:** `babylon.cs.uh.edu`, clone at `~/uhaics.github.io`, cron
  `7 */6 * * * $HOME/uhaics.github.io/scripts/publish.sh >> $HOME/uhaics.github.io/state/publish.log 2>&1`.
  It pushes with the deploy key `~/.ssh/uhaics_deploy` (GitHub deploy key "babylon.cs.uh.edu publisher",
  write access) and commits as "uhaics-bot (babylon)", only when events actually changed.
- babylon runs Python 3.10, so `tomli` is installed with `python3 -m pip install --user tomli`.
- **Health:** `state/publish.log` on babylon, and `docs/data/status.json` (per-source counts and errors).
  For email alerts, add `MAILTO=...` above the cron line.
- **LLM:** vLLM on `shiraz2.cs.uh.edu:8000` (Qwen3.6-35B-A3B), reached from babylon. The key is
  `OPENAI_API_KEY`, exported in babylon's `~/.bashrc`, past its non-interactive guard, so cron doesn't
  see it. `state/env` (not committed, sourced by `publish.sh`) loads that line from `~/.bashrc`.
  `LLM_BASE_URL` / `LLM_MODEL` in `state/env` override the config.
- Because babylon commits data to `main`, run `git pull` before editing elsewhere.

## Maintenance

- **Missing event:** visitors use "Suggest an event" (GitHub issue form) → add it to `manual_events.toml`.
- **New source:** add a `[[source]]` to `config.toml`; for a new format, add an adapter in
  `aggregator/sources/` (a `fetch(cfg, now, root) -> list[Event]` function) and register it in `sources/__init__.py`.
- **Wrong inclusions/exclusions:** adjust `trusted_units`, `review_unit_patterns`,
  `exclude_title_patterns`, or the term lists in `classify.py`; add a test case in `tests/`.
- `docs/data/status.json` shows per-source counts and errors for the latest run.
