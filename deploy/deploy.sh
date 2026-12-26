#!/usr/bin/env bash
# Roll out a version on the VM: update the code, pull the image of THIS commit, back up the
# database, restart the stack, wait until the API (and the assistant, if it is on) is healthy.
#
#   deploy/deploy.sh              deploy the latest commit of main (wait for a green CI first:
#                                 the image of a commit exists only after the `image` job)
#   deploy/deploy.sh --sha <sha>  deploy exactly this commit (what CI runs through
#                                 deploy/ssh-entry.sh); see "Guards" below
#   deploy/deploy.sh --no-git     do not touch git; with IMAGE_TAG=<sha> this is the rollback:
#                                 IMAGE_TAG=<old sha> deploy/deploy.sh --no-git
#
# Guards (git modes only; the rollback skips them on purpose):
#   - one deploy at a time (a lock), so a manual run and a CI run never overlap;
#   - a commit older than the one already here is skipped (exit 0): two CI runs can finish out of
#     order, and the older one must not roll the newer one back;
#   - a commit that changes only docs/tests (NO_DEPLOY_PATHS) updates the code, restarts nothing;
#   - every variable of deploy/env.prod.example must exist in .env, checked before any change.
#
# Migrations only go forward (the `migrate` service). A rollback of the image does not undo
# them: if a migration has to be undone, restore the pre-deploy backup (docs/DEPLOY.md).
set -euo pipefail
SELF="$(realpath "${BASH_SOURCE[0]}")"
cd "$(dirname "${SELF}")/.."

COMPOSE=(docker compose -f docker-compose.prod.yml)
HEALTH_TIMEOUT_S=120
HEALTH_POLL_S=3
UNUSED_IMAGE_AGE="168h" # unused images older than a week are deleted
LOCK_FILE="${DEPLOY_LOCK_FILE:-/tmp/agent-hub-deploy.lock}"
LOCK_WAIT_S="${DEPLOY_LOCK_WAIT_S:-900}" # a running deploy takes minutes: wait for it
SHA_PATTERN='^[0-9a-f]{40}$'
# Paths that do not change what runs. Anything not listed here (including deploy/) is deployed.
NO_DEPLOY_PATHS=("docs/*" "tests/*" ".github/*" "README.md")

MODE="latest"
SHA=""
case "${1:-}" in
    "") ;;
    --no-git) MODE="no-git" ;;
    --sha)
        MODE="sha"
        SHA="${2:-}"
        [[ "${SHA}" =~ ${SHA_PATTERN} ]] || { echo "--sha needs a 40-character commit SHA." >&2; exit 2; }
        ;;
    *) echo "Usage: deploy/deploy.sh [--sha <sha> | --no-git]" >&2; exit 2 ;;
esac

die() { echo "$*" >&2; exit 1; }

# Reads one variable from .env without sourcing the file (a password may contain `$` or `#`).
env_value() {
    grep -sE "^$1=" .env | tail -n 1 | cut -d= -f2- || true
}

is_commit() {
    [[ "$1" =~ ${SHA_PATTERN} ]] && git cat-file -e "$1^{commit}" 2> /dev/null
}

# older_than A B: A is a proper ancestor of B.
older_than() {
    [[ "$1" != "$2" ]] && git merge-base --is-ancestor "$1" "$2"
}

# Succeeds when every file changed between two commits is listed in NO_DEPLOY_PATHS.
only_no_deploy_changes() {
    local path pattern ignored
    while IFS= read -r path; do
        ignored=0
        for pattern in "${NO_DEPLOY_PATHS[@]}"; do
            # shellcheck disable=SC2053  # an unquoted right side is a glob on purpose
            if [[ "${path}" == ${pattern} ]]; then
                ignored=1
                break
            fi
        done
        (( ignored == 1 )) || return 1
    done < <(git diff --name-only "$1" "$2")
}

# service_status <service>: the health of its container, "none" without one.
service_status() {
    local id status="none"
    id="$("${COMPOSE[@]}" ps -q "$1")"
    if [[ -n "${id}" ]]; then
        status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "${id}")"
    fi
    echo "${status}"
}

# wait_healthy <service>: fails the deploy when it is not healthy in time.
wait_healthy() {
    local service="$1" status waited=0
    echo "==> Waiting for ${service} (up to ${HEALTH_TIMEOUT_S} s)"
    while true; do
        status="$(service_status "${service}")"
        [[ "${status}" == "healthy" ]] && return 0
        if (( waited >= HEALTH_TIMEOUT_S )); then
            echo "${service} is not healthy (status: ${status}). Last logs:" >&2
            "${COMPOSE[@]}" logs --tail 30 migrate "${service}" >&2
            exit 1
        fi
        sleep "${HEALTH_POLL_S}"
        waited=$(( waited + HEALTH_POLL_S ))
    done
}

take_lock() {
    exec 9> "${LOCK_FILE}"
    flock -w "${LOCK_WAIT_S}" 9 || die "Another deploy has been running for more than ${LOCK_WAIT_S} s."
}

# Moves the checkout to the target commit, then starts this script again from the NEW code, so a
# change of deploy.sh itself takes effect in the same deploy. Exits here when there is nothing to do.
update_code() {
    local target head deployed
    git fetch --quiet origin main
    if [[ "${MODE}" == "sha" ]]; then
        target="${SHA}"
        { is_commit "${target}" && git merge-base --is-ancestor "${target}" origin/main; } \
            || die "${target} is not a commit of origin/main."
    else
        target="$(git rev-parse origin/main)"
    fi
    head="$(git rev-parse HEAD)"
    deployed="$(env_value IMAGE_TAG)"

    if older_than "${target}" "${head}" || { is_commit "${deployed}" && older_than "${target}" "${deployed}"; }; then
        echo "==> ${target:0:12} is older than what is already here: skipping"
        exit 0
    fi

    # The check of the API keeps a failed earlier deploy from hiding behind a docs-only commit.
    if is_commit "${deployed}" && [[ "${target}" != "${deployed}" ]] \
        && only_no_deploy_changes "${deployed}" "${target}" && [[ "$(service_status api)" == "healthy" ]]; then
        git merge --ff-only --quiet "${target}"
        echo "==> No runtime changes since ${deployed:0:12}: the code is updated, nothing restarted"
        exit 0
    fi

    git merge --ff-only --quiet "${target}"
    DEPLOY_REEXEC=1 IMAGE_TAG="${target}" exec "${SELF}" --no-git
}

# Every variable of the example must be in .env (an empty value is fine: a token may be unused).
# A missing one would crash-loop the new version, so the deploy stops before touching anything.
check_env_keys() {
    local key missing=()
    while IFS= read -r key; do
        grep -q "^${key}=" .env || missing+=("${key}")
    done < <(sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' deploy/env.prod.example)
    if (( ${#missing[@]} > 0 )); then
        die "Missing in .env (see deploy/env.prod.example): ${missing[*]}"
    fi
}

[[ -f .env ]] || die "No .env here: copy deploy/env.prod.example and fill it in."

if [[ -z "${DEPLOY_REEXEC:-}" ]]; then
    take_lock # the re-started script inherits it
    if [[ "${MODE}" != "no-git" ]]; then
        update_code
    fi
fi

check_env_keys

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

# Caddyfile is mounted as a single file: after `git merge` the running container still sees the
# old one and `up -d` does not notice. Recreate Caddy only when the two differ.
if [[ -n "$("${COMPOSE[@]}" ps -q --status running caddy)" ]] \
    && ! "${COMPOSE[@]}" exec -T caddy cat /etc/caddy/Caddyfile | cmp -s - deploy/Caddyfile; then
    echo "==> Caddyfile changed: recreating caddy"
    "${COMPOSE[@]}" up -d --force-recreate --no-deps caddy
fi

wait_healthy api
# `config --services` lists only the services of the active profiles.
if "${COMPOSE[@]}" config --services | grep -x orchestrator > /dev/null; then
    wait_healthy orchestrator
fi

docker image prune --all --force --filter "until=${UNUSED_IMAGE_AGE}" > /dev/null
echo "==> Done"
"${COMPOSE[@]}" ps
