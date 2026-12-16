#!/usr/bin/env bash
# Cron entry example (06:00 Toronto time):
#   0 6 * * * /path/to/serp-parser-mvp/scripts/run_daily.sh >> /path/to/serp-parser-mvp/data/cron.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."
[ -d .venv ] && source .venv/bin/activate
python -m serp_parser run
