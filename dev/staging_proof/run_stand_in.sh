#!/usr/bin/env bash
# Prove the sending sheet's runner against the stand-in shop, on a laptop site. Nothing leaves the laptop.
# Git Bash, on the laptop:
#   bash run_stand_in.sh <container> <laptop site> "<evidence folder on the laptop>" [line numbers, such as 1,2,3]
# The evidence of the run is copied into a folder of its own under the evidence folder.
set -euo pipefail
export MSYS_NO_PATHCONV=1
CONTAINER=${1:?container}
SITE=${2:?laptop site}
OUT=${3:?evidence folder}
LINES=${4:-}
case "$SITE" in *.localhost) ;; *) echo "Refused: only a laptop site (*.localhost)."; exit 2;; esac
BENCH=/home/frappe/frappe-bench
ARGS="--site $SITE --stand-in"
[ -n "$LINES" ] && ARGS="$ARGS --lines $LINES"
set +e
docker exec "$CONTAINER" bash -c "cd $BENCH/sites && ../env/bin/python ../apps/cetech_commerce_bridge/dev/staging_proof/run_sending_sheet.py $ARGS"
CODE=$?
set -e
RUN=$(docker exec "$CONTAINER" bash -c "ls -1d $BENCH/sites/$SITE/private/staging_proof/*_stand-in 2>/dev/null | tail -1")
mkdir -p "$OUT"
[ -n "$RUN" ] && docker cp "$CONTAINER:$RUN" "$OUT/" && echo "Evidence copied to $OUT/$(basename "$RUN")"
exit $CODE
