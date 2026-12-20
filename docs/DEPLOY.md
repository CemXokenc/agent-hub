# Deploy runbook (Oracle VM, arm64)

The state of the work and the decisions are in docs/HANDOFF.md. This file is what to type.
Layout on the VM: the repository in `/opt/agent-hub` (cloned over https, it is public), the
settings in `/opt/agent-hub/.env` (never in Git), the backups in `~/backups/agent-hub`.

How it fits together:
- GitHub Actions (job `image` in `.github/workflows/ci.yml`) builds the arm64 image after a green
  CI run on `main` and pushes it to `ghcr.io/cemxokenc/agent-hub:<commit sha>` (and `:latest`).
- `deploy/deploy.sh` on the VM pulls the code and the image of the SAME commit, makes a backup,
  starts the stack. `docker-compose.prod.yml`: postgres, redis, migrate (one-shot), api, worker,
  and the bots chosen by `COMPOSE_PROFILES`. No port is published: the API is internal.

## 0. Once: the image must exist and be public
1. Merge the deploy commits to `main`; wait for a green CI run, including the job `image`.
2. GitHub -> your profile -> Packages -> `agent-hub` -> Package settings -> Change visibility ->
   Public (a new package is private; without this the VM cannot pull it without a login).
3. Check the history for secrets before relying on a public repo (a pre-commit hook with gitleaks
   already runs locally): `gitleaks detect` or `git log -p -S "token"`.

## 1. Prepare the VM (once)
```bash
ssh ubuntu@<IP>
sudo apt-get update && sudo apt-get install -y git
sudo mkdir -p /opt/agent-hub && sudo chown ubuntu: /opt/agent-hub
git clone https://github.com/CemXokenc/agent-hub.git /opt/agent-hub
cd /opt/agent-hub && sudo deploy/setup-vm.sh
```
`setup-vm.sh`: time zone Europe/Kyiv, 2 GB swap, Docker Engine, fail2ban, SSH hardening (keys
only, no root). BEFORE closing the session open a second one and check that you can log in. Log
out and in once (the `docker` group).

Firewall: the Oracle Ubuntu image allows only SSH in iptables, and the Security List of the VCN
should allow only port 22 in. The stack publishes no ports, so nothing else is needed. Do not
add ufw on top, and do not run `netfilter-persistent reload` while Docker runs (it wipes the
chains of Docker: restart Docker afterwards).

Check that the containers can reach the internet (the bots need it):
```bash
docker run --rm curlimages/curl -s -o /dev/null -w "discord: %{http_code}\n" https://discord.com/api/v10/gateway
docker run --rm curlimages/curl -s -o /dev/null -w "telegram: %{http_code}\n" https://api.telegram.org/
```
Any 2xx/3xx/4xx code means the container got through (Telegram answers 302). Only `000` or
"Could not resolve host" is a problem. Do not test with Python urllib: Discord answers 403 to its
default User-Agent, which looks like a network error but is not.

Paste commands into the SSH terminal one block at a time: a big paste can get mangled.

## 2. Settings
```bash
cd /opt/agent-hub
cp deploy/env.prod.example .env && chmod 600 .env
nano .env     # POSTGRES_PASSWORD (openssl rand -base64 24), the Telegram token
```
Only the Telegram bot at first (`COMPOSE_PROFILES=telegram`). Stop the local copy of the bot
first: one token can be used by one running copy only.

## 3. First load of the data (instead of a full raider.io sync)
On the PC (PowerShell, dev stack running; make sure the local DB is migrated: `uv run alembic current`).
Do NOT use `>` for the dump in PowerShell: it corrupts binary files.
```powershell
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB" -f /tmp/agent_hub.dump'
docker compose cp postgres:/tmp/agent_hub.dump .\agent_hub.dump
docker compose exec -T postgres rm /tmp/agent_hub.dump
scp .\agent_hub.dump ubuntu@<IP>:/home/ubuntu/agent_hub.dump
```
On the VM:
```bash
cd /opt/agent-hub
deploy/restore.sh ~/agent_hub.dump     # into the EMPTY database, before the first deploy
deploy/deploy.sh                        # pulls the image, migrates, starts everything
rm ~/agent_hub.dump                     # the dump is the whole database
```
Compare the numbers with the PC (use plain quotes, no nested `sh -c`, in PowerShell):
`docker compose exec -T postgres psql -U postgres -d agent_hub -At -c "select count(*) from characters"`
(on the VM the same command must print the same number).
Check: `docker compose ps` (api healthy, worker and telegram Up), `docker compose logs --tail 30 worker`,
`/start` and `/guilds` in Telegram (Telegram keeps the messages sent while the bot was off for up
to 24 hours, so the bot answers them at the first start). The worker runs by its schedule (HANDOFF, decision 7); the
first jobs show in the log at their time.

## 4. Backups
```bash
sudo install -m 644 deploy/agent-hub-backup.cron /etc/cron.d/agent-hub-backup   # nightly 03:10
deploy/backup.sh                 # the first one by hand
deploy/restore-check.sh          # proves that it can be restored (into a temporary database)
```
Local: 7 daily + 4 weekly copies. A copy OFF the VM is required: set `BACKUP_REMOTE` in `.env` to
an rclone destination (the nightly file is copied there, files older than 35 days are deleted).
Oracle Object Storage (Always Free) with the instance principal needs no keys on the VM, but it
needs a dynamic group and a policy that lets the VM write objects to the bucket; a sketch of
the rclone remote (`rclone config`), to be checked against the Oracle and rclone docs:
```
[oci]
type = oracleobjectstorage
provider = instance_principal_auth
namespace = <object storage namespace>
compartment = <compartment OCID>
region = eu-frankfurt-1
```
Test it: `rclone lsd oci:`. Fallback without any cloud: pull `~/backups/agent-hub/weekly` to the PC
with `scp` from time to time. A failed backup is silent: look at `~/backups/agent-hub/backup.log`.
Disaster: `deploy/restore.sh <file> --wipe`, then `deploy/deploy.sh --no-git`.

## 5. Updating and rollback
```bash
deploy/deploy.sh                                  # latest main (after a green CI run)
IMAGE_TAG=<old sha> deploy/deploy.sh --no-git     # roll back the image
```
`deploy.sh` makes a `pre-deploy` backup first. Migrations only go forward: if one has to be undone,
restore that backup. A deploy during a pass over the characters interrupts it; this is safe
(the rest goes first next time).
A change of the clock (Ukraine: last Sunday of March and October): `docker compose restart worker`
(arq reads the UTC offset at the start).

## 6. Replacing the old Discord bot (details: HANDOFF, "15b")
1. Developer Portal, the OLD application 1171424011897544704: enable "Message Content Intent".
2. TEST bot first: in `.env` set the token of the test application (1581815521291280507) and
   `UAWOWRANKING_DISCORD_GUILD_ID` (your server), `COMPOSE_PROFILES=telegram,discord`,
   `docker compose up -d`. Try the slash commands and the role request.
3. Stop the OLD bot (two programs cannot use one token).
4. Put the token of the old application in `.env`, clear `UAWOWRANKING_DISCORD_GUILD_ID` (then the
   commands are global and REPLACE the old set), `docker compose up -d discord`. Check the role
   request in a server (permissions: view channels, send messages, embed links, add reactions,
   read message history).
5. Keep the old bot stopped for a week as a way back.

## 7. Everyday commands
```bash
cd /opt/agent-hub
docker compose ps                         # state (COMPOSE_FILE is set in .env)
docker compose logs -f --tail 50 worker   # also: api, telegram, discord, migrate
docker compose restart telegram
docker stats --no-stream                  # memory: compare with the mem_limit values
docker compose run --rm --no-deps api python -m scripts.api_keys --help   # scripts in the image
```
Do not run `scripts.sync_*` while the worker runs (one raider.io budget).
