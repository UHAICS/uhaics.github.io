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

git add docs/data
# Skip the commit when only timestamps changed, to keep history readable.
# Not grep -q: it exits at the first match, the writers get SIGPIPE, and with pipefail a big
# diff would read as "no changes".
if git diff --cached -U0 docs/data | grep -E '^[+-][^+-]' \
    | grep -vE '"generated"|DTSTAMP|lastBuildDate|"seconds"' >/dev/null; then
  git commit -q -m "Update events $(date +%Y-%m-%dT%H:%M)" && git push -q && echo "$(date -Is) published"
else
  git reset -q docs/data
  git checkout -q -- docs/data
  echo "$(date -Is) no changes"
fi
exit "$rc"
