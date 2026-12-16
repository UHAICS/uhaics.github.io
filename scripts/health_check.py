"""Used by .github/workflows/site-health.yml: is the site healthy?

Reads docs/data/status.json and prints a Markdown issue body. Exit code 1 = unhealthy.
Unhealthy means: babylon's alerts (a source or the LLM bad for 2+ runs in a row), or
status.json older than MAX_AGE_HOURS (the updater stopped; it commits a heartbeat daily).
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

MAX_AGE_HOURS = 36


def check(status: dict, now: datetime) -> list[str]:
    problems = []
    age = (now - datetime.fromisoformat(status["generated"])).total_seconds() / 3600
    if age > MAX_AGE_HOURS:
        problems.append(f"**The updater on babylon hasn't published for {age:.0f} hours** (last run "
                        f"{status['generated']}). Check the cron job and `state/publish.log` on babylon.cs.uh.edu.")
    for a in status.get("alerts", []):
        what = "The LLM" if a["what"] == "llm" else f"Source `{a['what']}`"
        problems.append(f"{what}: {a['detail']} ({a['runs']} runs in a row)")
    return problems


def main() -> int:
    status = json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else "docs/data/status.json").read_text())
    problems = check(status, datetime.now(timezone.utc))
    if not problems:
        print("All sources healthy.")
        return 0
    print("Opened automatically by the *site health* workflow from `docs/data/status.json`; "
          "it closes itself once everything is healthy again.\n")
    print("\n".join(f"- {p}" for p in problems))
    print("\nA source that keeps failing usually means its page changed layout: its parser is in "
          "`aggregator/sources/`. Its upcoming events stay on the site (carried over) meanwhile.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
