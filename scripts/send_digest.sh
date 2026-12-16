#!/usr/bin/env bash
# Monday-morning cron on babylon: send "This week in computing & AI at UH".
#   30 7 * * 1  $HOME/uhaics.github.io/scripts/send_digest.sh >> $HOME/uhaics.github.io/state/digest.log 2>&1
# Channels come from state/env (DIGEST_SLACK_WEBHOOK, DIGEST_TEAMS_WEBHOOK, DIGEST_SMTP_*): see aggregator/digest.py.
set -uo pipefail
cd "$(dirname "$0")/.."
[ -f state/env ] && . state/env
git pull --rebase --autostash -q || echo "WARN: git pull failed; sending from local data"
echo "$(date -Is) $(python3 -m aggregator digest --send)"
