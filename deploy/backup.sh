#!/usr/bin/env bash
# Backup of the database: pg_dump in the custom format, checked, rotated, copied off the VM.
#
#   deploy/backup.sh              nightly backup (cron, see deploy/agent-hub-backup.cron)
#   deploy/backup.sh pre-deploy   a label for the file name (used by deploy.sh); local only
#
# Files: $BACKUP_DIR/daily (kept 7 days), $BACKUP_DIR/weekly (the Sunday copy, kept 28 days).
# Off the VM: if BACKUP_REMOTE is set in .env (an rclone destination, for example
# `oci:agent-hub-backups`), the nightly file is copied there and files older than 35 days are
# deleted from it. An error anywhere makes the script exit with a non-zero code.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
umask 077

LABEL="${1:-nightly}"
BACKUP_DIR="${BACKUP_DIR:-${HOME}/backups/agent-hub}"
DAILY_KEEP_DAYS=7
WEEKLY_KEEP_DAYS=28
REMOTE_KEEP_DAYS=35
SUNDAY=7 # `date +%u`: Monday is 1
COMPOSE=(docker compose -f docker-compose.prod.yml)

# Reads one variable from .env without sourcing the file (a password may contain `$` or `#`).
env_value() {
    grep -sE "^$1=" .env | tail -n 1 | cut -d= -f2- || true
}

log() { echo "$(date '+%F %T') $*"; }

mkdir -p "${BACKUP_DIR}/daily" "${BACKUP_DIR}/weekly"
file="${BACKUP_DIR}/daily/agent_hub_${LABEL}_$(date +%Y%m%d_%H%M%S).dump"

log "dump -> ${file}"
# The variables are the ones of the container (set by compose), so the password stays out of here.
# shellcheck disable=SC2016  # single quotes on purpose: $POSTGRES_* expand inside the container
"${COMPOSE[@]}" exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' \
    > "${file}.partial"
# An unreadable archive is worth nothing: list its contents before trusting it.
"${COMPOSE[@]}" exec -T postgres pg_restore --list < "${file}.partial" > /dev/null
mv "${file}.partial" "${file}"
log "ok, $(du -h "${file}" | cut -f1)"

if [[ "${LABEL}" == "nightly" ]]; then
    if [[ "$(date +%u)" == "${SUNDAY}" ]]; then
        cp "${file}" "${BACKUP_DIR}/weekly/"
    fi

    remote="$(env_value BACKUP_REMOTE)"
    if [[ -n "${remote}" ]]; then
        log "copy to ${remote}"
        rclone copyto "${file}" "${remote}/$(basename "${file}")"
        rclone delete "${remote}" --min-age "${REMOTE_KEEP_DAYS}d"
    else
        log "BACKUP_REMOTE is not set: the copy stays on the VM only"
    fi
fi

find "${BACKUP_DIR}/daily" -name '*.dump' -mtime "+${DAILY_KEEP_DAYS}" -delete
find "${BACKUP_DIR}/weekly" -name '*.dump' -mtime "+${WEEKLY_KEEP_DAYS}" -delete
