#!/usr/bin/env bash
# Proves that the newest backup can really be restored: restores it into a TEMPORARY database
# (the real one is not touched), prints a few numbers and drops the temporary database.
# Run it once after the cron is set up, and from time to time.
#
#   deploy/restore-check.sh [dump file]     default: the newest file in $BACKUP_DIR/daily
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

BACKUP_DIR="${BACKUP_DIR:-${HOME}/backups/agent-hub}"
CHECK_DB="restore_check"
COMPOSE=(docker compose -f docker-compose.prod.yml)

dump="${1:-$(find "${BACKUP_DIR}/daily" -name '*.dump' -printf '%T@ %p\n' | sort -n | tail -n 1 | cut -d' ' -f2-)}"
[[ -n "${dump}" && -f "${dump}" ]] || { echo "No backup file found." >&2; exit 1; }
echo "==> Restoring ${dump} into the temporary database ${CHECK_DB}"

drop_check_db() {
    "${COMPOSE[@]}" exec -T postgres sh -c "dropdb -U \"\$POSTGRES_USER\" --if-exists ${CHECK_DB}"
}
trap drop_check_db EXIT

drop_check_db
"${COMPOSE[@]}" exec -T postgres sh -c "createdb -U \"\$POSTGRES_USER\" ${CHECK_DB}"
"${COMPOSE[@]}" exec -T postgres sh -c \
    "pg_restore -U \"\$POSTGRES_USER\" -d ${CHECK_DB} --no-owner --no-acl --exit-on-error" < "${dump}"

echo "==> guilds / characters / alembic revision:"
"${COMPOSE[@]}" exec -T postgres sh -c "psql -U \"\$POSTGRES_USER\" -d ${CHECK_DB} -At -F ' / ' -c \
    'SELECT (SELECT count(*) FROM guilds), (SELECT count(*) FROM characters), \
(SELECT version_num FROM alembic_version)'"
echo "==> OK, the backup can be restored"
