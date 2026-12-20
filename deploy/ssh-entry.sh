#!/usr/bin/env bash
# The forced command of the CI deploy key (the `command=` option in ~/.ssh/authorized_keys, see
# docs/DEPLOY.md). Whatever the client asks for, the key can only do this: deploy a commit of
# origin/main that is not older than the one on the VM. The SHA is checked here and again in
# deploy.sh, and it never goes through a shell.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

sha="${SSH_ORIGINAL_COMMAND:-}"
if [[ ! "${sha}" =~ ^[0-9a-f]{40}$ ]]; then
    echo "Refused: expected a 40-character commit SHA." >&2
    exit 2
fi
exec deploy/deploy.sh --sha "${sha}"
