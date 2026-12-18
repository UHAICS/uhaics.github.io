#!/usr/bin/env bash
# Runs on babylon from cron: fetch + classify, then push docs/data/ to GitHub (Pages serves /docs).
#
#   crontab -e
#   MAILTO=you@example.edu
#   0 */6 * * *  /path/to/seminar-aggregator/scripts/publish.sh >> /path/to/seminar-aggregator/state/publish.log 2>&1
#
# Optional LLM settings can live in state/env (not committed), e.g.:
#   export LLM_BASE_URL=http://localhost:8000/v1
#   export LLM_MODEL=Qwen/Qwen2.5-7B-Instruct
set -uo pipefail
cd "$(dirname "$0")/.."
mkdir -p state
[ -f state/env ] && . state/env

if command -v flock >/dev/null; then
  exec 9>state/publish.lock
  flock -n 9 || { echo "$(date -Is) another run is in progress"; exit 0; }
fi

echo "$(date -Is) start"
git pull --rebase --autostash -q || echo "WARN: git pull failed; publishing on top of local state"

python3 -m aggregator run > state/last_status.json
rc=$?
if [ "$rc" -ne 0 ] && [ "$rc" -ne 2 ]; then
  echo "ERROR: aggregator crashed (exit $rc); nothing published" >&2
  exit "$rc"
fi
[ "$rc" -eq 2 ] && echo "WARN: some sources are unhealthy, see state/last_status.json" >&2

# People page: take the latest profiles from the Research Hub on this machine. If that fails, the
# page keeps its current people.json and the events are published as usual.
HUB_DIR="${HUB_DIR:-/opt/research-hub}"
if [ -r "$HUB_DIR/util/profiles/export_people.py" ]; then
  python3 "$HUB_DIR/util/profiles/export_people.py" docs/data/people.json \
    || echo "WARN: People page not updated" >&2
else
  echo "WARN: People page not updated: no export script in $HUB_DIR" >&2
fi

git add docs/data
# Skip the commit when only timestamps changed, to keep history readable.
# Not grep -q: it exits at the first match, the writers get SIGPIPE, and with pipefail a big
# diff would read as "no changes".
if git diff --cached -U0 docs/data | grep -E '^[+-][^+-]' \
    | grep -vE '"generated"|DTSTAMP|lastBuildDate|"seconds"' >/dev/null; then
  git commit -q -m "Update events $(date +%Y-%m-%dT%H:%M)" && git push -q && echo "$(date -Is) published"
elif [ $(( $(date +%s) - $(git log -1 --format=%ct -- docs/data/status.json 2>/dev/null || echo 0) )) -gt 86400 ]; then
  # Nothing changed for a day: commit the fresh status.json anyway, so the "site health"
  # workflow can tell a quiet week from a dead updater.
  git reset -q docs/data && git add docs/data/status.json
  git commit -q -m "Heartbeat $(date +%Y-%m-%dT%H:%M)" && git push -q && echo "$(date -Is) heartbeat"
  git checkout -q -- docs/data
else
  git reset -q docs/data
  git checkout -q -- docs/data
  echo "$(date -Is) no changes"
fi
exit "$rc"
