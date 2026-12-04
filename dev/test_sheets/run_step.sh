#!/usr/bin/env bash
# One step of the test sheets' stand-in data, on a laptop site (docs/test_sheets/README.md).
# Git Bash, on the laptop:
#   bash dev/test_sheets/run_step.sh <container> <laptop site> <step> [what]
# such as: bash dev/test_sheets/run_step.sh cb-sheets cbsheets.localhost prepare
# Nothing leaves the laptop: no shop is reached and no key is used.
set -euo pipefail
export MSYS_NO_PATHCONV=1
CONTAINER=${1:?container}
SITE=${2:?laptop site}
STEP=${3:?step}
shift 3
case "$SITE" in *.localhost) ;; *) echo "Refused: only a laptop site (*.localhost)."; exit 2;; esac
BENCH=/home/frappe/frappe-bench
ARGS=""
for WHAT in "$@"; do ARGS="$ARGS '$WHAT'"; done
docker exec "$CONTAINER" bash -c "cd $BENCH/sites && ../env/bin/python -W ignore ../apps/cetech_commerce_bridge/dev/test_sheets/sheet_data.py '$SITE' '$STEP' $ARGS"
