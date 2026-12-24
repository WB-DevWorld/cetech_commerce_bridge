#!/bin/bash
# Rehearse putting the store app on pim.cetechbpa.com, on a throwaway copy of the site.
#
#   bash -s <image> <backup stamp> <checks folder> [examples] < rehearse_on_copy.sh    (on the server, as root)
#
#   <image>         the suite image that holds cetech_pim and cetech_commerce_bridge, by tag or digest
#   <backup stamp>  the date part of a backup in the site's private/backups, e.g. 20261113_134659
#   <checks folder> a folder on the server that holds check_after_migrate.py (from cetech_pim)
#                   From store app 0.2.0 it may also hold check_send_list.py (from this
#                   repository); it is then run too, and puts one change on the copy's send list.
#   examples        also, on the copy only: load the example products and remove them again.
#                   The checks folder must then also hold try_examples_on_copy.py
#
# It does what the upgrade will do, in the same order: install the store app if the copy does not
# have it yet, then migrate. Record counts are taken before and after, and the checks are run.
#
# Everything made here is named pimrehearse-*, has no published port, sits on its own network,
# and is removed at the end, also when a step fails. The live stack is only read: its sites
# volume is mounted read-only to reach the backup file.
#
# This is cetech_pim/dev/practice_site/rehearse_migrate_on_copy.sh with the install step added.
set -uo pipefail

NEW="${1:?image}"
STAMP="${2:?backup stamp}"
LIVE_SITES=cetecherpnext-erpfrontend-q1zikz_suite-sites
BACKUP="/livesites/pim.cetechbpa.com/private/backups/${STAMP}-pim_cetechbpa_com-database.sql.gz"
CHECKS="${3:?checks folder}"
EXAMPLES="${4:-}"
DBP="$(openssl rand -hex 16)"
ADM="$(openssl rand -hex 16)"

cleanup() {
	docker rm -fv pimrehearse-db pimrehearse-redis >/dev/null 2>&1
	docker volume rm pimrehearse-sites >/dev/null 2>&1
	docker network rm pimrehearse-net >/dev/null 2>&1
	echo "== cleaned up: $(docker ps -a --format '{{.Names}}' | grep -c pimrehearse) containers, $(docker volume ls --format '{{.Name}}' | grep -c pimrehearse) volumes, $(docker network ls --format '{{.Name}}' | grep -c pimrehearse) networks left"
}
trap cleanup EXIT
cleanup >/dev/null

docker network create pimrehearse-net >/dev/null
docker volume create pimrehearse-sites >/dev/null
docker run -d --name pimrehearse-db --network pimrehearse-net -e MARIADB_ROOT_PASSWORD="$DBP" mariadb:11.8 \
	--character-set-server=utf8mb4 --collation-server=utf8mb4_unicode_ci --skip-character-set-client-handshake >/dev/null
docker run -d --name pimrehearse-redis --network pimrehearse-net redis:8.6-alpine >/dev/null
for _ in $(seq 1 40); do
	docker exec pimrehearse-db healthcheck.sh --connect --innodb_initialized >/dev/null 2>&1 && break
	sleep 2
done

docker run --rm --name pimrehearse-bench --network pimrehearse-net \
	-v pimrehearse-sites:/home/frappe/frappe-bench/sites \
	-v "$LIVE_SITES":/livesites:ro -v "$CHECKS":/checks:ro \
	-e DBP="$DBP" -e ADM="$ADM" -e BACKUP="$BACKUP" -e EXAMPLES="$EXAMPLES" \
	--entrypoint bash "$NEW" -c '
set -uo pipefail
cd /home/frappe/frappe-bench
quiet() { tr "\r" "\n" | grep -v "^Updating\|^Importing\|^$\|SyntaxWarning\|analyzer = \|def __init__\|RuntimeWarning\|^Successfully"; }
ls -1 apps > sites/apps.txt
bench set-config -g db_host pimrehearse-db
bench set-config -gp db_port 3306
bench set-config -g redis_cache redis://pimrehearse-redis:6379
bench set-config -g redis_queue redis://pimrehearse-redis:6379
bench set-config -g redis_socketio redis://pimrehearse-redis:6379
bench new-site rehearse.local --db-root-password "$DBP" --admin-password "$ADM" --mariadb-user-host-login-scope=% 2>&1 | quiet | tail -1
bench --site rehearse.local restore "$BACKUP" --db-root-password "$DBP" --force 2>&1 | quiet | tail -1
echo "== before"
bench --site rehearse.local list-apps 2>/dev/null | grep cetech
(cd sites && ../env/bin/python /checks/check_after_migrate.py rehearse.local counts 2>/dev/null | tail -1 > /tmp/before.json; cat /tmp/before.json)
echo "== the store app"
if bench --site rehearse.local list-apps 2>/dev/null | grep -q cetech_commerce_bridge; then
	echo "already installed on the copy: nothing to install"
else
	bench --site rehearse.local install-app cetech_commerce_bridge > /tmp/install.log 2>&1
	echo "install-app exit code: $?"
	grep -n -i "error\|traceback\|exception\|failed" /tmp/install.log | head -10
fi
echo "== migrate"
START=$(date +%s)
bench --site rehearse.local migrate > /tmp/migrate.log 2>&1
echo "migrate exit code: $? after $(( $(date +%s) - START )) seconds"
grep -n -i "error\|traceback\|exception\|failed" /tmp/migrate.log | head -10
echo "== after"
bench --site rehearse.local list-apps 2>/dev/null | grep cetech
(cd sites && ../env/bin/python /checks/check_after_migrate.py rehearse.local counts 2>/dev/null | tail -1 > /tmp/after.json; cat /tmp/after.json)
if cmp -s /tmp/before.json /tmp/after.json; then echo "record counts: the same before and after"; else echo "record counts: DIFFERENT before and after"; fi
(cd sites && ../env/bin/python /checks/check_after_migrate.py rehearse.local 2>&1 | quiet)
if [ -f /checks/check_send_list.py ]; then
	echo "== the send list"
	(cd sites && ../env/bin/python /checks/check_send_list.py rehearse.local try 2>&1 | quiet)
fi
if [ "$EXAMPLES" = "examples" ]; then
	echo "== example products, on the copy only"
	(cd sites && ../env/bin/python /checks/try_examples_on_copy.py rehearse.local items-file /tmp/pim_example_items.csv 2>&1 | quiet)
	bench --site rehearse.local data-import --file /tmp/pim_example_items.csv --doctype Item --type insert --mute-emails 2>&1 | quiet | tail -1
	(cd sites && ../env/bin/python /checks/try_examples_on_copy.py rehearse.local 2>&1 | quiet)
fi
'
echo "== bench container exit code: $?"
