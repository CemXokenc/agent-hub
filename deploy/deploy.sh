#!/usr/bin/env bash
# Roll out a version on the VM: pull the code, pull the image of THIS commit, back up the
# database, restart the stack, wait until the API is healthy.
#
#   deploy/deploy.sh            deploy the latest commit of main (wait for a green CI first:
#                               the image of a commit exists only after the `image` job)
#   deploy/deploy.sh --no-git   do not touch git; with IMAGE_TAG=<sha> this is the rollback:
#                               IMAGE_TAG=<old sha> deploy/deploy.sh --no-git
#
# Migrations only go forward (the `migrate` service). A rollback of the image does not undo
# them: if a migration has to be undone, restore the pre-deploy backup (docs/DEPLOY.md).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

COMPOSE=(docker compose -f docker-compose.prod.yml)
HEALTH_TIMEOUT_S=120
HEALTH_POLL_S=3
UNUSED_IMAGE_AGE="168h" # unused images older than a week are deleted

[[ -f .env ]] || { echo "No .env here: copy deploy/env.prod.example and fill it in." >&2; exit 1; }

if [[ "${1:-}" != "--no-git" ]]; then
    git pull --ff-only
fi

IMAGE_TAG="${IMAGE_TAG:-$(git rev-parse HEAD)}"
export IMAGE_TAG
echo "==> Deploying image tag: ${IMAGE_TAG}"

# Keep the tag in .env, so a later plain `docker compose up -d` does not jump to another version.
if grep -q '^IMAGE_TAG=' .env; then
    sed -i "s|^IMAGE_TAG=.*|IMAGE_TAG=${IMAGE_TAG}|" .env
else
    echo "IMAGE_TAG=${IMAGE_TAG}" >> .env
fi

echo "==> Pulling images"
if ! "${COMPOSE[@]}" pull; then
    echo "Pull failed. Is the CI run of this commit finished and green (job 'image')?" >&2
    echo "Is the GHCR package public?" >&2
    exit 1
fi

if [[ -n "$("${COMPOSE[@]}" ps -q --status running postgres)" ]]; then
    echo "==> Backup before the deploy"
    deploy/backup.sh pre-deploy
else
    echo "==> Postgres is not running (first deploy?): no backup"
fi

echo "==> Starting the stack (migrations run first)"
"${COMPOSE[@]}" up -d --remove-orphans

echo "==> Waiting for the API (up to ${HEALTH_TIMEOUT_S} s)"
waited=0
while true; do
    api_id="$("${COMPOSE[@]}" ps -q api)"
    status="none"
    if [[ -n "${api_id}" ]]; then
        status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "${api_id}")"
    fi
    [[ "${status}" == "healthy" ]] && break
    if (( waited >= HEALTH_TIMEOUT_S )); then
        echo "The API is not healthy (status: ${status}). Last logs:" >&2
        "${COMPOSE[@]}" logs --tail 30 migrate api >&2
        exit 1
    fi
    sleep "${HEALTH_POLL_S}"
    waited=$(( waited + HEALTH_POLL_S ))
done

docker image prune --all --force --filter "until=${UNUSED_IMAGE_AGE}" > /dev/null
echo "==> Done"
"${COMPOSE[@]}" ps
