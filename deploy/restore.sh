#!/usr/bin/env bash
# shellcheck disable=SC2016  # single quotes on purpose: $POSTGRES_* expand inside the container
# Restores a dump into the REAL database (the first load of the local data, or a disaster).
# Stops everything that uses the database first. Refuses to touch a database that already has
# tables, unless --wipe is given (then the name of the database must be typed to confirm).
#
#   deploy/restore.sh <dump file>           into an empty database (the first load)
#   deploy/restore.sh <dump file> --wipe    replace the data (disaster recovery)
#
# Afterwards start the stack: deploy/deploy.sh --no-git (the migrations run on start, so a dump
# older than the code is brought up to date).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

COMPOSE=(docker compose -f docker-compose.prod.yml)
READY_TIMEOUT_S=60

dump="${1:-}"
[[ -n "${dump}" && -f "${dump}" ]] || { echo "Usage: $0 <dump file> [--wipe]" >&2; exit 1; }
wipe="${2:-}"

pg() { "${COMPOSE[@]}" exec -T postgres sh -c "$1"; }

echo "==> Stopping the services that use the database"
"${COMPOSE[@]}" --profile discord --profile telegram stop worker api discord telegram || true

echo "==> Starting Postgres"
"${COMPOSE[@]}" up -d postgres
waited=0
until pg 'pg_isready -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; do
    (( waited >= READY_TIMEOUT_S )) && { echo "Postgres does not start." >&2; exit 1; }
    sleep 1
    waited=$(( waited + 1 ))
done

tables="$(pg "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -At -c \"SELECT count(*) FROM pg_tables WHERE schemaname = 'public'\"")"
if [[ "${tables}" != "0" ]]; then
    if [[ "${wipe}" != "--wipe" ]]; then
        echo "The database already has ${tables} tables. Use --wipe to replace the data." >&2
        exit 1
    fi
    db_name="$(pg 'echo "$POSTGRES_DB"')"
    read -r -p "This DELETES all data in '${db_name}'. Type the database name to confirm: " answer
    [[ "${answer}" == "${db_name}" ]] || { echo "Not confirmed." >&2; exit 1; }
    pg 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"'
fi

echo "==> Restoring ${dump}"
pg 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-acl --exit-on-error' < "${dump}"
echo "==> Restored. Start the stack: deploy/deploy.sh --no-git"
