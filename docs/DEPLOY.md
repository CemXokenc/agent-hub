# Deploy runbook (Oracle VM, arm64)

The state of the work and the decisions are in docs/HANDOFF.md. This file is what to type.
Layout on the VM: the repository in `/opt/agent-hub` (cloned over https, it is public), the
settings in `/opt/agent-hub/.env` (never in Git), the backups in `~/backups/agent-hub`.

How it fits together:
- GitHub Actions (job `image` in `.github/workflows/ci.yml`) builds the arm64 image after a green
  CI run on `main` and pushes it to `ghcr.io/cemxokenc/agent-hub:<commit sha>` (and `:latest`).
- The job `deploy` (same file) then connects to the VM over SSH and runs `deploy/deploy.sh` for
  that commit: see section 8. By hand the same script runs without arguments.
- `deploy/deploy.sh` on the VM pulls the code and the image of the SAME commit, makes a backup,
  starts the stack. `docker-compose.prod.yml`: postgres, redis, migrate (one-shot), api, worker,
  and the bots chosen by `COMPOSE_PROFILES`. No port is published, except 80/443 of `caddy` when
  the profile `web` is on (section 9): the API is internal.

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
should allow only port 22 in. The stack publishes no ports until the website is switched on
(section 9), so nothing else is needed before that. Do not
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
Local: 7 daily + 4 weekly copies. Off the VM: the nightly file goes to Google Drive, encrypted by
rclone (`crypt`), and is kept there for 35 days.

Before deploying the version that added `BACKUP_PING_URL`: add the line `BACKUP_PING_URL=` to
`/opt/agent-hub/.env`, otherwise the deploy job is red.

### 4.1 Once: an own Google OAuth client
rclone's shared client is being retired in 2026. Follow "Making your own client_id" on
https://rclone.org/drive/ with these differences:
- add only the scope `https://www.googleapis.com/auth/drive.file` (rclone sees only its own files);
- **publish the app** ("In production"). In "Testing" the token expires after 7 days. If the
  publish button is greyed out, Google wants a home page and a privacy policy URL first (under
  Branding; the site address is enough for that button). A failed **branding verification**
  afterwards can be ignored: only the status on the Audience page matters.

Keep the client id and secret in a password manager. With `drive.file` the files are visible only
to the client that created them: a new client would not see the old backups.

### 4.2 Once: rclone on the VM
```bash
sudo deploy/setup-vm.sh     # installs the pinned rclone; the other steps are already done
rclone config               # as the deploy user, NOT with sudo (cron reads this user's config)
```
1. `n`, name `gdrive`, type `drive`, own client id and secret, scope `drive.file`, the rest default.
   Answer `n` to the web browser question: rclone prints a `rclone authorize ...` command. Run it on
   the PC (`winget install Rclone.Rclone`), log in, paste the result back into the VM.
2. `n`, name `gcrypt`, type `crypt`, remote `gdrive:agent-hub-backups`, encrypt file and directory
   names (the defaults), then a password AND a second password (salt).

Generate each of the two with `openssl rand -base64 24`.

**Save both passwords in a password manager, outside the VM.** Without them the copies are useless.
`~/.config/rclone/rclone.conf` holds them (only obscured) and the token: keep it `chmod 600`.

### 4.3 The monitor
A failed backup is otherwise silent. Create a check on a "dead man's switch" service (for example
healthchecks.io): period 1 day, grace a few hours, notification by email or Telegram.

### 4.4 Switch it on and check
In `/opt/agent-hub/.env`:
```
BACKUP_REMOTE=gcrypt:nightly
BACKUP_PING_URL=<the URL of the check>
```
```bash
deploy/backup.sh                       # ends with "monitor pinged"
rclone ls gcrypt:nightly               # readable names
rclone ls gdrive:agent-hub-backups     # encrypted names
# the real proof: restore what was downloaded from Drive
# (run one command at a time: the scripts read stdin and swallow the rest of a pasted block)
rclone copy gcrypt:nightly /tmp/from-drive
deploy/restore-check.sh "$(ls -t /tmp/from-drive/*.dump | head -n 1)"
rm -rf /tmp/from-drive
```

### 4.5 A second copy on the PC (by hand, now and then)
PowerShell; `<VM_IP>` is the address of the VM. These files are NOT encrypted.
```powershell
scp -r ubuntu@<VM_IP>:backups/agent-hub/weekly "$HOME\agent-hub-backups"
```

### 4.6 The VM is lost
On the new machine install rclone and create the same two remotes (same client id, same two
passwords), then `rclone copy gcrypt:nightly ~/from-drive` and `deploy/restore.sh <file> --wipe`.
`.env` is not in the backup: keep its secrets in the password manager too.

## 5. Updating and rollback
CI deploys every green commit of `main` by itself (section 8). By hand:
```bash
deploy/deploy.sh                                  # latest main (after a green CI run)
IMAGE_TAG=<old sha> deploy/deploy.sh --no-git     # roll back the image (the only rollback; manual)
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
docker compose logs -f --tail 50 worker   # also: api, telegram, discord, migrate, web, caddy, orchestrator
docker compose restart telegram
docker stats --no-stream                  # memory: compare with the mem_limit values
docker compose run --rm --no-deps api python -m scripts.api_keys --help   # scripts in the image
```
Do not run `scripts.sync_*` while the worker runs (one raider.io budget).

## 8. Auto-deploy from CI
After a green run on `main` the job `deploy` runs `ssh` with a dedicated key. In `authorized_keys`
the key has a forced command: it can only run `deploy/ssh-entry.sh`, which accepts a 40-character
commit SHA (nothing else) and runs `deploy/deploy.sh --sha <sha>`. Guards in `deploy.sh`:
- a lock: a manual run and a CI run never overlap (the second waits up to 15 minutes);
- a commit OLDER than the one already on the VM is skipped, the job stays green (two CI runs can
  finish out of order; this also means a stolen key cannot roll the VM back);
- a commit that changes only `docs/`, `tests/`, `.github/`, `README.md` updates the code and
  restarts nothing (the list is `NO_DEPLOY_PATHS` in the script; `IMAGE_TAG` stays as it was);
  if the API is not healthy at that moment, the full deploy runs anyway;
- every variable of `deploy/env.prod.example` must exist in `.env` (an empty value is fine),
  otherwise the deploy stops BEFORE the stack is touched. A new variable therefore needs a line
  in `/opt/agent-hub/.env` on the VM; add it, then Actions -> the red run -> "Re-run failed jobs".

A failed deploy = a red job and an email from GitHub; fix it, then re-run or push a new commit.
The log of a run is public in a public repository: `deploy.sh` prints no settings. The rollback
stays manual (section 5): migrations only go forward.

### One-time setup (in this order)
0. Push the commit with this stage. The `deploy` job of that run turns red (no secrets yet).
1. VM: `cd /opt/agent-hub && deploy/deploy.sh` (loads the new files; they are in Git).
   Check `ls -l deploy/ssh-entry.sh`: it must be executable (`-rwx`).
2. PC (PowerShell), in a folder OUTSIDE the repo, so the private key cannot get into a commit:
   `mkdir $HOME\dk ; cd $HOME\dk ; ssh-keygen -t ed25519 -C github-deploy -f .\deploy_key`.
   Press Enter twice: an empty passphrase, CI cannot type one.
3. VM: `nano ~/.ssh/authorized_keys`, add ONE line: `command="/opt/agent-hub/deploy/ssh-entry.sh",restrict `
   followed by the content of `deploy_key.pub` (one line, `ssh-ed25519 AAAA... github-deploy`).
4. Pin the host key. VM: `echo "<IP> $(cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub)"`. The
   printed line (`<IP> ssh-ed25519 AAAA...`) is the value of `DEPLOY_KNOWN_HOSTS`. It comes from
   the VM itself, so no fingerprint comparison is needed. (`ssh-keyscan` of Windows OpenSSH fails
   with "unsupported KEX method", do not use it.)
5. Try the key by hand: `ssh -i .\deploy_key -o IdentitiesOnly=yes ubuntu@<IP> hello` must print
   `Refused: expected a 40-character commit SHA.` and never give a shell. Without
   `IdentitiesOnly=yes` ssh may offer your usual key first and open a normal shell: that proves
   nothing (CI always passes the option).
6. GitHub: Settings -> Environments -> New environment `production` -> Deployment branches:
   Selected branches -> `main`. Environment secrets: `DEPLOY_HOST` (the IP), `DEPLOY_USER`
   (`ubuntu`), `DEPLOY_SSH_KEY` (`Get-Content .\deploy_key -Raw | Set-Clipboard`, then paste;
   CRLF from Windows is stripped by the job), `DEPLOY_KNOWN_HOSTS` (the line of step 4).
7. PC: `cd $HOME ; Remove-Item -Recurse -Force $HOME\dk` (only after the key is in the secret).
8. Actions -> the red run -> "Re-run failed jobs". Green means the chain works.

To revoke: delete the line from `authorized_keys` and the secret `DEPLOY_SSH_KEY`.

## 9. The website (stage 15c)
The site is two containers of the profile `web`: `web` (the pages, a client of the API) and
`caddy` (HTTPS, the only thing that publishes ports 80 and 443). Until `web` is in
`COMPOSE_PROFILES` neither runs and nothing is open, so a deploy of the code is safe.

### 9.0 Before the first deploy of this version (otherwise the deploy job is red)
`deploy/deploy.sh` stops when a variable of `deploy/env.prod.example` is missing in `.env`. The new
one is `SITE_HOST`. On the VM:
```bash
cd /opt/agent-hub
grep -q '^SITE_HOST=' .env || echo 'SITE_HOST=' >> .env      # an empty value is fine for now
grep -n 'SITE_HOST\|COMPOSE_PROFILES' .env                  # check
```

### 9.1 The IP and the address
The production address is `agent-hub-ua.duckdns.org`.
1. Reserve the IP FIRST. An ephemeral public IP cannot be turned into a reserved one with the same
   value, so the address changes. Check the type: Compute -> Instances -> the instance ->
   Networking -> Attached VNICs -> the VNIC -> IP administration. If it is "Ephemeral":
   - Networking -> IP management -> Reserved public IPs -> reserve one (before removing anything);
   - on IP administration: the private IP -> Edit -> "No public IP" -> Update (SSH drops and the
     VM is offline, so not between 20:00 and 02:40), then Edit -> "Reserved public IP" -> the new one.
2. A new IP breaks the auto-deploy: in the GitHub environment `production` set `DEPLOY_HOST` to
   the new IP and `DEPLOY_KNOWN_HOSTS` to the line printed on the VM (put the real IP in place of
   203.0.113.10), then re-run the `deploy` job of the newest run:
   `echo "203.0.113.10 $(cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub)"`
3. https://www.duckdns.org -> add the domain -> put the reserved IP into "current ip" (the site
   offers the IP of your home connection: replace it) -> "update ip".
4. PowerShell: `nslookup agent-hub-ua.duckdns.org` must show the VM IP.

### 9.2 Open ports 80 and 443
1. Required. Oracle Console -> Networking -> Virtual cloud networks -> your VCN -> your subnet ->
   its Security List -> "Add Ingress Rules", twice: Source CIDR `0.0.0.0/0`, IP protocol TCP,
   Destination port `80`; and the same with `443`.
2. Probably NOT needed: the iptables of the VM. A port published by Docker goes through the NAT
   and FORWARD chains of Docker, not through the INPUT chain where the Ubuntu image has its
   REJECT rule (this is how Docker works, but it was not tested on your VM). So skip it, do 9.3,
   and come back here only if the site cannot be reached from outside while
   `docker compose ps` shows `caddy` running with `0.0.0.0:80->80` and `0.0.0.0:443->443`.
   Then, on the VM, look at the rules first:
```bash
sudo iptables -L INPUT -n --line-numbers
```
   Find the number N of the `REJECT` rule and insert before it (replace N):
```bash
sudo iptables -I INPUT N -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT N -m state --state NEW -p tcp --dport 443 -j ACCEPT
```
   These rules are lost on a reboot. Do NOT run `netfilter-persistent reload` (it wipes the chains
   of Docker); if you want them to stay, ask first: saving them also saves the chains of Docker.
3. Check from your own machine (PowerShell), after 9.3:
   `Test-NetConnection agent-hub-ua.duckdns.org -Port 80` and `... -Port 443` must say
   `TcpTestSucceeded : True`.

### 9.3 Switch it on
```bash
cd /opt/agent-hub
nano .env      # SITE_HOST=agent-hub-ua.duckdns.org   and ADD web to COMPOSE_PROFILES, keeping the others: telegram,discord,web
docker compose up -d
docker compose ps                       # web and caddy: running, web: healthy
docker compose logs --tail 30 caddy     # look for "certificate obtained successfully"
```
Then open https://agent-hub-ua.duckdns.org in a browser and in a phone. If the certificate is not
obtained, the usual causes are: the DuckDNS record points to another IP (9.1), port 80 is closed
(9.2), or `SITE_HOST` is empty (Caddy then serves only `localhost`).

### 9.4 Check and switch off
`deploy.sh` recreates `caddy` when `deploy/Caddyfile` changed (the file is mounted alone, so the
running container keeps the old one). By hand: `docker compose up -d --force-recreate caddy`.

The REST API is public under `/api` (docs: `/api/docs`): GET only, no `/sync-runs`, 60 requests per
minute per address (`app/core/public_api.py`). A rollback to an image older than these rules keeps
the Caddyfile, so that API would be public WITHOUT them: then remove the `/api` blocks from
`deploy/Caddyfile` and recreate `caddy`.

```bash
docker stats --no-stream                # memory of web and caddy against their mem_limit
docker compose logs --tail 50 web
docker compose stop caddy web           # switch the site off; the API and the bots keep running
```
To remove the site for good, take `web` out of `COMPOSE_PROFILES` and run
`docker compose up -d --remove-orphans`.

## 10. The assistant (chat of the website, stage 16a)
One more container, `orchestrator`, of the profile `assistant`. It has no published port: only
`web` calls it, so it is useless without the profile `web`. Until `assistant` is in
`COMPOSE_PROFILES` it does not run, and with an empty `ORCHESTRATOR_URL` the site has no login.

### 10.0 Before the first deploy of this version (otherwise the deploy job is red)
`deploy/deploy.sh` requires every variable of `deploy/env.prod.example` in `.env`. On the VM:
```bash
cd /opt/agent-hub
for key in ORCHESTRATOR_LLM_API_KEY ORCHESTRATOR_CLOUDFLARE_ACCOUNT_ID ORCHESTRATOR_CLOUDFLARE_API_TOKEN ORCHESTRATOR_URL; do grep -q "^$key=" .env || echo "$key=" >> .env; done
grep -c '^ORCHESTRATOR_' .env      # 4
```

### 10.1 Keys
- Groq: https://console.groq.com. Enable Zero Data Retention, then create a key. The free limits
  are counted per organization, so local runs and `scripts.eval_agent` use the same quota.
- Cloudflare (optional fallback): the account id and a token with the "Workers AI" permission.

### 10.2 Switch it on
```bash
cd /opt/agent-hub
nano .env      # the keys; ORCHESTRATOR_URL=http://orchestrator:8000; ADD assistant to COMPOSE_PROFILES
docker compose up -d
docker compose ps                              # orchestrator and web: healthy
docker compose logs --tail 30 orchestrator
docker compose exec api alembic current        # the revision of the newest file in migrations/
```
An empty `ORCHESTRATOR_LLM_API_KEY` makes the service restart again and again (see its log).

### 10.3 Login codes
A code works once and for 10 minutes. Without `--admin` a user has 5 messages a minute and 10 in
24 hours.
```bash
docker compose run --rm --no-deps api python -m scripts.invite <name> --admin
```
To block a user, set `users.is_active = false` (his sessions stop working too).

### 10.4 Check and memory
Log in on the site, ask for the guild progress, then a refinement. After that and again after a day:
```bash
docker stats --no-stream      # orchestrator against its mem_limit (256m is an estimate)
free -h                       # memory and swap of the VM
```

### 10.5 Switch it off
```bash
nano .env      # ORCHESTRATOR_URL= (empty) and take assistant out of COMPOSE_PROFILES
docker compose up -d web
docker compose --profile assistant rm -sf orchestrator
```

### 10.6 Free text in the Telegram bot (stage 16b)
Before the push of this version, on the VM (otherwise the deploy job is red):
```bash
cd /opt/agent-hub
grep -q '^ORCHESTRATOR_TELEGRAM_BOT_SECRET=' .env || echo "ORCHESTRATOR_TELEGRAM_BOT_SECRET=$(openssl rand -hex 32)" >> .env
```
It needs the assistant switched on (10.2). An empty value switches free text off. A value shorter
than 32 characters stops the orchestrator from starting.
```bash
docker compose logs telegram | grep "goes to the assistant"   # yes
```

### 10.7 Free text in the Discord bot (stage 16b)
Before the push of this version, on the VM (otherwise the deploy job is red). The role ids: in
Discord switch on Settings -> Advanced -> Developer Mode, then Server settings -> Roles -> "..." ->
Copy Role ID. Ids of roles of all servers go into one list, with commas.
```bash
cd /opt/agent-hub
grep -q '^ORCHESTRATOR_DISCORD_BOT_SECRET=' .env || echo "ORCHESTRATOR_DISCORD_BOT_SECRET=$(openssl rand -hex 32)" >> .env
grep -q '^UAWOWRANKING_DISCORD_ASSISTANT_ROLE_IDS=' .env || echo "UAWOWRANKING_DISCORD_ASSISTANT_ROLE_IDS=" >> .env
nano .env    # put the role ids after UAWOWRANKING_DISCORD_ASSISTANT_ROLE_IDS=
```
Empty role list = direct messages only. An empty secret switches free text off. The secret must
differ from the Telegram one. After a change of `.env`:
`docker compose -f docker-compose.prod.yml up -d`.

### Weekly audit of the assistant
The worker writes the report of the previous week every Monday at 08:00 into the volume `reports`.
The files hold users' texts.

```
cd /opt/agent-hub
# write one now (--week 2026-12-30 = the week of that day; default: the previous week)
docker compose -f docker-compose.prod.yml run --rm worker python -m scripts.weekly_audit
# copy all reports out of the worker
docker compose -f docker-compose.prod.yml cp worker:/app/reports ~/audit-reports
```
