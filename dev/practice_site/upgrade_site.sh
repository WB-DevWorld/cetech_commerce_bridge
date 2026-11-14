#!/bin/bash
# Upgrade pim.cetechbpa.com after a Deploy of an image that holds both CETECH apps:
# backup, install the store app if the site does not have it yet, migrate, compare record
# counts, run the checks.
# THIS CHANGES THE SITE. Run it only on the owner's go-ahead, after he has pressed Deploy.
#
#   bash -s <pim version> <store app version> <checks folder> < upgrade_site.sh    (on the server, as root)
#
#   <pim version>        the cetech_pim version the new image holds, e.g. 0.14.0
#   <store app version>  the cetech_commerce_bridge version it holds, e.g. 0.1.0
#   <checks folder>      a folder on the server that holds check_after_migrate.py (from cetech_pim)
#
# It stops before changing anything if the app containers do not all run one image, or if the
# code in the container is not the two versions named. It prints the backup's date stamp: copy
# that backup off the server straight away.
#
# The store app is installed before the migrate, so that the store plan record types change
# owner in one step and their screens are never missing (docs/DELIVERY.md).
#
# This is cetech_pim/dev/practice_site/upgrade_site.sh with the store app added.
set -uo pipefail

VERSION="${1:?cetech_pim version, e.g. 0.14.0}"
STORE_VERSION="${2:?cetech_commerce_bridge version, e.g. 0.1.0}"
CHECKS="${3:?checks folder}"
PROJECT=cetecherpnext-erpfrontend-q1zikz
B=$PROJECT-backend-1
SITE=pim.cetechbpa.com
BENCH=/home/frappe/frappe-bench

fail() { echo "STOPPED: $*"; exit 1; }
[ -f "$CHECKS/check_after_migrate.py" ] || fail "no check_after_migrate.py in $CHECKS"

echo "== the stack"
images="$(for c in $(docker ps --filter "name=$PROJECT" --format '{{.Names}}' | grep -v -e '-db-' -e redis); do docker inspect --format '{{.Image}}' "$c"; done | sort -u)"
[ "$(echo "$images" | wc -l)" = "1" ] || fail "the app containers run different images: $images"
echo "all app containers run image ${images:7:12}"
code="$(docker exec $B bash -c "cd $BENCH && env/bin/python -c 'import cetech_pim; print(cetech_pim.__version__)'")"
[ "$code" = "$VERSION" ] || fail "the containers hold cetech_pim $code, not $VERSION. Has Deploy been pressed?"
store="$(docker exec $B bash -c "cd $BENCH && env/bin/python -c 'import cetech_commerce_bridge; print(cetech_commerce_bridge.__version__)'" 2>/dev/null)"
[ "$store" = "$STORE_VERSION" ] || fail "the containers hold cetech_commerce_bridge '$store', not $STORE_VERSION. Is this the image with both apps?"
echo "code in the containers: cetech_pim $code, cetech_commerce_bridge $store"
docker exec $B bash -c "cd $BENCH && bench --site $SITE list-apps 2>/dev/null | grep cetech"

docker cp "$CHECKS/check_after_migrate.py" $B:/tmp/check_after_migrate.py
# From store app 0.2.0: the send list's own checks, when the checks folder holds them. They read only.
[ -f "$CHECKS/check_send_list.py" ] && docker cp "$CHECKS/check_send_list.py" $B:/tmp/check_send_list.py
cleanup() { docker exec -u root $B rm -f /tmp/check_after_migrate.py /tmp/check_send_list.py /tmp/pim_before.json /tmp/pim_after.json /tmp/pim_migrate.log /tmp/pim_install.log; }
trap cleanup EXIT

echo "== backup"
docker exec $B bash -c "cd $BENCH && bench --site $SITE backup --with-files 2>&1 | grep -i 'database:\|successfully'" || fail "the backup"
docker exec $B bash -c "cd $BENCH/sites/$SITE/private/backups && S=\$(ls -t | head -1 | cut -c1-15) && echo BACKUP_STAMP=\$S && sha256sum \$S-* && gzip -t \$S-*-database.sql.gz" || fail "the backup does not read to the end"

echo "== counts before"
docker exec $B bash -c "cd $BENCH/sites && ../env/bin/python /tmp/check_after_migrate.py $SITE counts 2>/dev/null | tail -1 | tee /tmp/pim_before.json"

echo "== the store app"
if docker exec $B bash -c "cd $BENCH && bench --site $SITE list-apps 2>/dev/null | grep -q cetech_commerce_bridge"; then
	echo "already installed on the site: nothing to install"
else
	docker exec $B bash -c "cd $BENCH && bench --site $SITE install-app cetech_commerce_bridge > /tmp/pim_install.log 2>&1; code=\$?; echo \"install-app exit code: \$code\"; grep -n -i 'error\|traceback\|exception\|failed' /tmp/pim_install.log | head -10; exit \$code" || fail "the install of the store app. The site is as that step left it; the backup above is from just before."
fi

echo "== migrate"
docker exec $B bash -c "cd $BENCH && START=\$(date +%s) && bench --site $SITE migrate > /tmp/pim_migrate.log 2>&1; code=\$?; echo \"migrate exit code: \$code after \$(( \$(date +%s) - START )) seconds\"; grep -n -i 'error\|traceback\|exception\|failed' /tmp/pim_migrate.log | head -10; exit \$code" || fail "the migrate. The site is as the migrate left it; the backup above is from just before."

echo "== counts after"
docker exec $B bash -c "cd $BENCH/sites && ../env/bin/python /tmp/check_after_migrate.py $SITE counts 2>/dev/null | tail -1 | tee /tmp/pim_after.json; if cmp -s /tmp/pim_before.json /tmp/pim_after.json; then echo 'record counts: the same before and after'; else echo 'record counts: DIFFERENT before and after'; fi"

echo "== checks"
docker exec $B bash -c "cd $BENCH && bench --site $SITE list-apps 2>/dev/null | grep cetech"
docker exec $B bash -c "cd $BENCH/sites && ../env/bin/python /tmp/check_after_migrate.py $SITE 2>&1 | grep '^ok\|^FAIL\|^note\|^ALL\|^FAILED'"
if [ -f "$CHECKS/check_send_list.py" ]; then
	echo "== the send list"
	docker exec $B bash -c "cd $BENCH/sites && ../env/bin/python /tmp/check_send_list.py $SITE 2>&1 | grep '^ok\|^FAIL\|^note\|^ALL\|^SEND'"
fi
curl -s -o /dev/null -w "site answers: %{http_code}\n" "https://$SITE/api/method/ping"
