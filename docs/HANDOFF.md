# Handoff (stage 16a, steps 1-4 done, step 5 done, the assistant is on; the site is public since 2026-12-22)

## Goal
1. UA WoW community platform: guilds and characters from raider.io (M+ scores, raid progress, UWF
   history, tournaments). One REST API; Discord bot, Telegram bot and website are thin clients.
2. Later a personal agent platform on the same base: orchestrator + modules as MCP servers.

## Environment
Windows + PowerShell, PyCharm, uv, Docker Desktop (Postgres 16, Redis 7), Python 3.12, GitHub
CemXokenc/agent-hub with CI. Old Discord bot files are a spec only.
Oracle Cloud instance (runs the production stack since 2026-12-20, see "Stage 15b" below):
region eu-frankfurt-1, shape
VM.Standard.A1.Flex with only 1 OCPU and 6 GB RAM (the free limit is 4 OCPU / 24 GB; a resize
needs a reboot and free capacity), Ubuntu 24.04 aarch64 (so all images must be arm64), user
`ubuntu`, SSH key login, a public IP, its own VCN. The IP and the OCID are not kept in the repo.

## Delivery of files
- Every new or changed file goes in ONE zip archive that keeps the repo structure (paths relative
  to the project root), so it can be unpacked over the repo. Only the files that changed, not the
  whole repo. docs/HANDOFF.md is part of the archive when a stage is finished.
- A zip cannot delete files: files to delete are listed in the reply (and as a PowerShell
  `git rm` command).

## Done (stages 1-13)
- Guilds, characters, tracking, sync_runs, rate-limited raider.io client (190 req / 120 s), importers.
- Per-character sync with M+ score history (seasons, character_scores, character_score_history).
  Queue by sync_attempted_at; missing characters get missing_since.
  `scripts.sync_characters --per-guild N` takes at most N characters of each guild (characters
  without a guild are skipped); `--limit 0` means no limit. Used to fill test data quickly.
- Private profiles: raider.io answers 403 "Profile is private" (checked by hand; 14 characters in
  the first full run). That is `CharacterPrivateError`: NOT a failure in a bulk sync (counted as ok,
  logged, never aborts a run); the character only goes to the back of the queue and is asked again
  on the next pass. No new column. POST /characters answers 422 (not 403: that would look like a
  refusal of our API key). Any other 403 stays an ordinary failure. A 400 "Could not find" is a
  missing character (for example one moved to another realm: its name gets a "-<digits>" suffix).
- Guild link: the roster sets guild_id only until the character's own profile has verified it.
- Auth: hashed API keys (header X-API-Key), scripts.api_keys.
- API: GET /health /guilds /characters /sync-runs /uwf; POST /guilds /characters /uwf/kills;
  DELETE /uwf/kills/{id}.
- UWF history (uwf_seasons, uwf_kills), scripts.import_uwf. Results are added by hand.
- Worker (ARQ): guilds 05:30, all characters 00/06/12/18 (5 h timeout), machine local time.
  One worker only (max_jobs = 1); do not run the sync scripts at the same time.
  This schedule was replaced by the one of stage 14 (decision 7); the code is in
  app/worker_constants.py.

## Stage 14: Discord bot (finished)
- app/bots/discord_bot: thin API client (config, replies, roles, pagination, bot; the API client
  itself is in app/bots/common since stage 15). No database
  access; own settings (UAWOWRANKING_DISCORD_TOKEN, optional UAWOWRANKING_DISCORD_GUILD_ID,
  shared API_URL). discord.py 2.7.
- Done: /guilds (raid progression ranking), /rank, /tournament, /uwf (results, champions,
  stats), /help, the role request auto-reply (/about_us and /rules were removed in stage 15).
  Long answers are one message with page
  buttons; "first" / "last" page buttons appear from 4 pages. /uwf with an expansion shows all
  its seasons in one message, season 1 on top (no pagination). All slash commands were tried
  on a server by the owner and work as agreed.
- All bot texts are English (the role request trigger stays Ukrainian).
- The bot needs the privileged "Message Content Intent" enabled in the Developer Portal.
- Run: API first, then `uv run python -m app.bots.discord_bot.bot`.
- The old bot's output is the reference, its implementation is not: everything below is built
  from scratch, by best practice.

### Agreed decisions of stage 14 (all points were discussed and approved by the owner)
1. **Constants.** Two levels. `Settings` (env) only for what differs between environments or is
   tuned at deploy (tokens, URLs, request budget). `constants.py` in each package for code-level
   numbers (page size, min score, timeouts, limits): typed, named, commented. Every process (bot,
   each future agent, the orchestrator) has its own `config.py` + `constants.py`. No magic numbers
   in new code; the existing ones were moved in a separate `refactor` commit (step 5, done).
   Where they live: `app/bots/common/constants.py`, `app/bots/discord_bot/constants.py`,
   `app/integrations/constants.py`,
   `app/modules/wow/constants.py` (also the column lengths of models.py and schemas.py),
   `app/modules/auth/constants.py`, `app/worker_constants.py`. HTTP statuses are
   `fastapi.status.HTTP_*` (API layer) or `http.HTTPStatus` (integrations). Left as text on
   purpose: values inside `Literal[...]` (a Literal cannot take a constant: the tournament
   format, the `role` filter of the router, `TournamentFormatChoice`), names of API fields and
   columns, `APIRouter(prefix=...)`, bot texts, strftime formats. `uwf_kills.realm_slug` is 64
   characters, `guilds.realm_slug` 100: an old inconsistency, kept (needs a migration to fix).
2. **Pagination.** Add "first" and "last" page buttons when there are 4 or more pages.
3. **/uwf.** With an expansion chosen (view=results): no pagination, all its seasons in one message
   (one embed per season), season 1 on top. Without an expansion: unchanged (newest first, pages).
   champions/stats are unchanged. If the text does not fit Discord limits, the owner will report it.
   An expansion has at most 3 seasons, so the fallback to pages (more than MAX_EMBEDS seasons) is
   only a safety net and never fires in practice.
4. **/guilds = raid progression ranking** (progress, world rank, pulls, best %). Stored in a table
   (raid slug, difficulty, killed/total, world rank, pulls, best %, updated_at) and refreshed by
   the worker, never by the command itself (about 200 raider.io requests per refresh). Refresh
   every 20 minutes between 20:00 and 02:40, ALL guilds each cycle (no skipping requests: fresh
   data in the raid window is the point); outside the window the stored data is served.
   Done: table `guild_raid_progress`, `GET /raids` and `GET /raids/progress`, the raids are listed
   in raids.py (the LAST one is the current raid). The embed
   footer shows how old the data is. Pulls and best % come from raider.io live-tracking
   boss-attempts (the owner verified the endpoint); keep the guards of the old code, make them
   cleaner, no `100.0` sentinel for "no data" (use NULL). The raid comes from a slug, not from
   hard-coded tiers 1/2/3.
- **Weekly gain** (/rank, Discord, Telegram, `/wow/rank`; not /tournament): `4276.4 (+54.2)`.
  API field `weekly_gain` = the sorted score minus the same column of the last
  `character_score_history` row before the weekly reset of the character's region (EU Wednesday
  04:00 UTC, US Tuesday 15:00 UTC, `WEEKLY_RESETS`; `weeks.py`). No table, job or migration.
  Hidden when zero; None without an earlier row (new in the database, or first keys of a season).
  Limits: `recorded_at` is the sync time, so keys run after the last sync before the reset count
  into the new week; a long unsynced character can carry older gains. WoW Forever uses the same
  reset times as retail; its exact EU hour is not confirmed by Blizzard.
  VERIFIED by the owner on 2026-12-24: the gain in brackets shows in /rank.
5. **/rank.** `GET /characters/ranking` (season, guilds, class, spec, role, min score, limit); the
   bot only passes parameters. Spec is chosen by name (autocomplete); the (class, spec) -> raider.io
   spec index map lives in code. The top 0.1% marker is the trophy emoji at the END of the line (so
   the layout is not broken): the character's OVERALL score >= the cutoff, whatever column is
   shown. The footer has a legend. Cutoffs: table `season_cutoffs` (season_id FK to
   `seasons`, region, score_p999, updated_at; PK season_id + region), refreshed daily at 07:00 by
   the worker (`sync_season_cutoffs`; a failed region keeps its old value). "Current season" =
   the newest row of `seasons` of the game version (confirmed in use by the owner). Known
   limit: when a new season appears, /rank shows no top 0.1% markers until the next 07:00 run.
   SILVER mark (top 1%, DONE 2026-12-21, verified live: raider.io's `p990.all` exists): column
   `season_cutoffs.score_p990` (nullable until the first refresh after the migration; run
   once after the deploy, on the VM: `docker compose run --rm --no-deps api python -m scripts.sync_cutoffs`,
   from `/opt/agent-hub`; the prod image has no `uv`), one request per region gives both
   values (`fetch_season_cutoffs` -> `RaiderIoCutoffs`). The API adds `in_silver_cutoff` (true also for
   the top 0.1%) and `silver_cutoffs` (region -> score); `in_top_cutoff` and `cutoffs` are unchanged.
   The bots and the site show 🏆 (top 0.1%), else 🎖️ (`SILVER_MARKER`, top 1%); the legend and /help
   explain both; `cutoff_marker` and `cutoff_summary` live in `bots/common/helpers.py`.
6. **/tournament.** A separate route; the query itself is a function in service.py shared with
   /rank; grouping by role and melee/ranged lives in the service, not in the bot. The guild is a
   named constant in the bot's constants: eu / howling-fjord / "Фортеця" (check the exact name
   in the DB). Two formats with self-explanatory choice names: "Tank / Healer / DPS" and "Tank /
   Healer / Melee DPS / Ranged DPS". Melee/ranged is decided by (class, spec), not by the spec
   name ("frost" exists in two classes). Minimum role score 1000 (a constant). A character may be
   in several lists. **tournament_custom is removed** (obsolete).
7. **Worker schedule** (machine local time; one worker, max_jobs = 1, so the raid window must
   stay free of long jobs):

   | Time | Job |
   |---|---|
   | 03:30 | characters, pass 1 (until ~07:00) |
   | 07:00 | season cutoffs (a few requests) |
   | 07:15 | guild rosters |
   | 09:00 | characters, pass 2 (until ~12:30) |
   | 14:30 | characters, pass 3 (until ~18:00) |
   | 20:00-02:40, every 20 min | raid progress |

   A pass takes about 3.5 h (estimate from ~19k characters at 190 req / 120 s).

### Order of work
1. ~~Bot: first/last page buttons and /uwf with an expansion.~~ Done, verified by the owner.
2. ~~Scores in the API, /rank, season cutoffs (migration, integration, worker job).~~ Done,
   verified by the owner.
3. ~~/tournament (remove tournament_custom).~~ Done, verified by the owner.
4. ~~Raid progress (migration, integration, use case in sync.py, worker job, endpoint) and
   /guilds.~~ Done, verified by the owner.
5. ~~Constants refactor (separate `refactor` commit).~~ Done. ruff, mypy, 289 tests against a
   real Postgres, `alembic check` clean (no schema change, no migration).

## Stage 15: bots cleanup, Telegram bot (finished)

### Part 1 (done): shared code + Discord changes
- `app/bots/common/`: `api.py` (ApiClient, ApiError; moved from discord_bot), `config.py`
  (`BaseBotSettings`: api_url), `constants.py` (API paths, API timeout, shared decisions such as
  TOURNAMENT_GUILD, RANK_DEFAULT_MIN_SCORE, ALL/NO_GUILD_WORD, TOP_MARKER, project links),
  `helpers.py` (age_text, parse_guilds, check_class_and_spec, project_links). Each bot keeps its own
  `config.py` (subclass with its token), `constants.py` (platform limits and UI) and rendering.
  Rendering is deliberately NOT shared: a Formatter abstraction was rejected by the owner
  (coupling between bots, regression risk for the Discord code). Possible later, with tests:
  the pure UWF logic (filter, group, placements).
- Discord: /about_us and /rules removed. The role request must be the WHOLE message
  `ROLE_REQUEST_TEXT` ("Слава Україні! ... @Counselor , видайте мені роль члена гільдії!🙂"),
  compared on `message.clean_content` (a mention reads "@Counselor"); case, extra spaces, the emoji
  and the space before a comma are ignored; a fragment or extra text is not a request. (The old
  code searched a fragment inside any message: that was the hack.) RULES_URL stays (the reply to a
  wrong request); the owner verified that the link still works.
- `SOURCE_URL` is now `SOURCE_CODE_URL` = https://github.com/CemXokenc/agent-hub. /help shows the
  links that are set (`project_links()`); README has a Links section.
- Links are set: Telegram https://t.me/uawowranking_bot; the Discord invite is built from
  `DISCORD_APPLICATION_ID` (the application of the OLD production bot, 1171424011897544704) and
  `DISCORD_BOT_PERMISSIONS` = 85056 (view channels, send messages, embed links, add reactions,
  read message history). The application of the owner's TEST bot is 1581815521291280507 (the dev
  token lives in the local .env). "Public Bot" must be on in the Developer Portal.
- Environment variables of ONE bot start with its name: UAWOWRANKING_DISCORD_TOKEN,
  UAWOWRANKING_DISCORD_GUILD_ID, UAWOWRANKING_TELEGRAM_TOKEN (`env_prefix` in the config.py of the
  bot). API_URL is shared and has no prefix. A name without the prefix (DISCORD_TOKEN) is NOT read,
  so a leftover variable cannot start another bot with a wrong token. More bots later = more
  packages `app/bots/<name>_bot/` with their own prefix. The owner renames the lines in his .env.
- Tried by the owner on a real Discord server and in real Telegram: everything works.
- ruff, mypy, 377 tests against a real Postgres.

### Done: the links task
The Telegram link and the Discord invite are in `app/bots/common/constants.py`, in /help of both
bots and in the README.

### Part 2 (done, verified live by the owner): Telegram bot, `app/bots/telegram_bot/`
- aiogram 3 (new dependency, approved), long polling (webhook later, at deploy). Own settings class
  with `UAWOWRANKING_TELEGRAM_TOKEN`; the process does not need the Discord token.
- Commands: /start, /help, /guilds, /rank, /tournament, /uwf. No /about_us, /rules, no role request.
- Arguments are text `key=value` with the same names as the Discord options
  (`/rank top=10 class=mage spec=frost role=dps rio=2500 guilds=Some Guild,none`); a token without
  `=` is appended to the previous value, so no quotes are needed. Unknown values get a hint.
- Replies: HTML parse mode, `html.escape` for every name from the API. 4096 characters per message.
- Pagination: inline buttons, `CallbackData`; the Reply is kept in memory (bounded cache, TTL 300 s,
  short id in the button, 64-byte limit of callback_data); an expired button answers "run the
  command again" and removes the keyboard; only the author can press the buttons.
- /uwf with an expansion: one message per season, season 1 first, no pagination.
- A handler for free text that answers "not supported yet": the seam for the orchestrator.
- Set the command menu at start (`set_my_commands`), a global error handler, the "typing" action.
- Tests: pure replies; handlers through `Dispatcher.feed_update` with a fake session; the API is
  faked with httpx.MockTransport. A live Telegram connection cannot be tried in the sandbox.
- As built: aiogram 3.34.0 (+ aiofiles, magic-filter; nothing else changed). Files: `bot.py`
  (`python -m app.bots.telegram_bot.bot`), `handlers.py` (`build_router(api, store)`), `args.py`,
  `replies.py`, `pagination.py`, `config.py` (`UAWOWRANKING_TELEGRAM_TOKEN`), `constants.py`.
- /guilds `raid` accepts a name or a slug (checked against /raids; an unknown raid lists the raids).
  Buttons show only the moves that lead somewhere plus "page/total". In groups the bot answers
  commands only (`/cmd@botname`), never free text; in a private chat any free text gets "I only
  understand commands for now" (the seam for the orchestrator), also the role request text.
- Duplicated on purpose (Discord code was not touched in this part): the pure UWF logic (filter,
  group) and the option length limits. UPDATE: the placements, the medal table and the statistics are
  now ONE shared module, `app/modules/wow/uwf_views.py` (used by the site and both bots, 15c polish 7).

## Stage 15b: Oracle deploy (DONE: running on the VM since 2026-12-20)
Runbook with the exact commands: **docs/DEPLOY.md**. What was built and decided (agreed with the
owner before writing):
- `Dockerfile`: ONE arm64 image for api, worker, migrate and both bots (python:3.12-slim, uv
  copied from the pinned image `ghcr.io/astral-sh/uv:0.12.13`, `uv sync --locked --no-dev`,
  non-root user, tzdata installed with apt because the worker schedule uses local time).
  `.dockerignore` keeps .env, tests, docs, dumps out. No new Python dependency.
- `docker-compose.prod.yml` (the dev `docker-compose.yml` is untouched): postgres 16, redis 7 (no
  persistence: the queue is disposable), `migrate` (one-shot `alembic upgrade head`; api and worker
  wait for it), api (healthcheck on /health), worker (ONE), bots by profile (`telegram`,
  `discord`; chosen by `COMPOSE_PROFILES` in .env). NO published ports: the API is internal.
  Each service gets only the variables it needs (the bots never see the database password).
  `TZ` comes from `APP_TIMEZONE` (default Europe/Kyiv). `mem_limit` values are estimates.
  `restart: always`, log rotation 10 MB x 3.
- CI (`.github/workflows/ci.yml`): new job `image` after a green `check`: native arm64 runner
  (`ubuntu-24.04-arm`, free for public repos), pushes `ghcr.io/cemxokenc/agent-hub:<sha>` and
  `:latest` from `main` only; a pull request only builds. The GHCR package must be switched to
  Public once (a new package is private).
- `deploy/`: `deploy.sh` (move git to the target commit with guards, pull the image of THIS commit,
  backup, `up -d`, wait for the API; `--sha <sha>` is what CI uses; `--no-git` + `IMAGE_TAG=<sha>`
  = rollback), `ssh-entry.sh` (forced command of the CI key, stage 15d), `backup.sh` (pg_dump -Fc, checked with
  `pg_restore --list`, 7 daily + 4 weekly, optional rclone copy off the VM via BACKUP_REMOTE),
  `restore-check.sh` (restores the newest backup into a temporary database), `restore.sh`
  (first load of the local dump, `--wipe` for a disaster), `setup-vm.sh` (time zone, swap, Docker,
  fail2ban, SSH hardening; does not touch the firewall), `agent-hub-backup.cron` (03:10),
  `env.prod.example`. Telegram stays on long polling (no inbound port, no domain).
- `.gitignore` now ignores `*.dump`. Scripts need the executable bit in Git:
  `git update-index --chmod=+x deploy/*.sh` (Windows does not keep it).
- Verified before the deploy (sandbox): the runtime-only environment (`uv sync --locked --no-dev`) imports the API, the
  worker and both bots and has the `alembic` and `arq` commands; ALL runtime dependencies have
  aarch64 wheels (`uv pip install --dry-run --python-platform aarch64-unknown-linux-gnu
  --only-binary :all:`), so the image needs no compiler; the compose file renders with
  `docker compose config` (v5.8.1); shellcheck is clean; the backup, restore-check and restore
  scripts were run against a real Postgres 16 (with `docker` replaced by a shim), including the
  refusal on a non-empty database, `--wipe`, the realm-slug trigger after a restore, and
  `alembic upgrade head` from scratch.
- Result on the VM (confirmed by the owner): the `image` job is green (build 45 s on the native
  arm64 runner); the GHCR package is public; `setup-vm.sh` ran (swap, Docker 29.10, fail2ban, SSH
  keys only, time zone Europe/Kyiv); containers reach the internet (Telegram 302; Discord answers
  403 to Python urllib because of its User-Agent, which is not a network problem); the local dump
  was restored with `restore.sh` and matches the PC: 105 guilds, 19219 characters, alembic
  `2654f9f36ce6`; `deploy.sh` pulled the image of the commit, made a pre-deploy backup, migrated,
  started everything; Telegram works (`/start`, `/help`, `/guilds`); the stack came back by itself
  after `sudo reboot`; `backup.sh` and `restore-check.sh` work (352 KB dump); the Discord bot works
  in DMs with the token of the OLD application (global commands, `UAWOWRANKING_DISCORD_GUILD_ID`
  empty). The test application was tried first (guild id set: commands only in that server).
- Memory at rest (docker stats): telegram 174 MiB, worker 99, api 79, postgres 64, discord 49,
  redis 19. The Telegram limit was raised from 256m to 384m.
- Lessons: with `GUILD_ID` set the commands exist only in that server (not in DMs): clear it for
  production. After a change in `.env` run `docker compose up -d`: only the changed services are
  recreated. Pasting many commands into the SSH terminal at once can mangle them. In PowerShell
  5.1 avoid nested quotes in `sh -c`.
- STILL TO WATCH (not yet seen): the first scheduled runs of the worker (`sync_characters_1430`
  etc.: `docker compose logs worker`), the role request in a real Discord server and the
  permissions of the bot there, Message Content Intent of the old application. After ~2026-12-27
  delete the old bot (`~/uawowguilds`, `~/uawowguilds.bak`, `~/old-crontab.bak`, `wowbot.service`)
  if all is well.
- Backups OFF the VM work (backup.log, first seen 2026-12-24 03:10): `deploy/backup.sh` copies the nightly
  dump to Google Drive with rclone (`crypt`), kept for 35 days; setup in DEPLOY.md, section 4.
  The external monitor (`BACKUP_PING_URL`) is pinged after the copy; its alert on a missed night
  is not tested. A restore from the Drive copy is not confirmed.
- Clock change: Ukraine moves the clock on the last Sunday of March (2027-03-28) and October:
  `docker compose restart worker` afterwards (arq reads the UTC offset at the start).

## Stage 15d: auto-deploy (DONE: the first live run of the `deploy` job was green, reported by the owner)
After a green CI run on `main` the job `deploy` (`needs: image`, push to `main` only) connects to
the VM over SSH and rolls out THAT commit. Runbook and the one-time setup: docs/DEPLOY.md, section 8.
Decisions (all approved by the owner):
- Plain `ssh` in a `run` step (no third-party action sees the private key), `StrictHostKeyChecking=yes`
  with the host key pinned in a secret. Secrets live in the GitHub Environment `production`
  (restricted to the branch `main`): `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`,
  `DEPLOY_KNOWN_HOSTS`. A dedicated passphrase-less ed25519 key.
- Forced command: `command="/opt/agent-hub/deploy/ssh-entry.sh",restrict ssh-ed25519 ...` in
  `authorized_keys`. `ssh-entry.sh` (in the repo) accepts only `^[0-9a-f]{40}$` from
  `SSH_ORIGINAL_COMMAND` and runs `deploy.sh --sha <sha>`; `deploy.sh` also requires the commit to
  be on `origin/main`. So even a stolen key can only deploy a commit of `main`, never an older one.
- Queue: job `concurrency: deploy-production`, `cancel-in-progress: false` (a running deploy is
  never cancelled; of the waiting ones the newest stays). `concurrency` does not order commits, so
  the real guard is on the VM: `deploy.sh` skips a commit that is a proper ancestor of HEAD or of
  the commit in `IMAGE_TAG` (exit 0, green job). A `flock` lock covers manual runs too.
- Docs-only commits: NOT `paths-ignore` (it would leave a commit of `main` without an image, and
  `deploy.sh` without arguments takes HEAD as the tag). The decision is on the VM: the target is
  compared with the commit in `IMAGE_TAG` (not with the push's `before`, which lies when a middle
  deploy was cancelled); when only `docs/`, `tests/`, `.github/`, `README.md` changed
  (`NO_DEPLOY_PATHS`) and the API is healthy, the code is fast-forwarded and nothing restarts.
- `deploy.sh` after `git merge --ff-only` starts itself again (`DEPLOY_REEXEC`, the lock is
  inherited), so a change of `deploy.sh` works in the same deploy. Before touching the stack it
  checks that every `KEY=` of `deploy/env.prod.example` is present in `.env` (empty is fine);
  a missing one = a red job, add it on the VM and "Re-run failed jobs".
- `IMAGE_TAG` in `.env` is the commit of the LAST deploy attempt (it is written before the pull),
  so a re-run of the same SHA is not treated as stale. The rollback stays manual
  (`IMAGE_TAG=<sha> deploy/deploy.sh --no-git`): migrations only go forward.
- Port 22 stays open to the world (GitHub runner IPs are thousands of changing ranges: no sensible
  allow-list); key login only, fail2ban, the forced command, the pinned host key.
- Accepted: a deploy restarts the worker; inside 20:00-02:40 one raid-progress cycle can be skipped.
  The Actions log of a public repo is public: `deploy.sh` prints no settings.
- Rejected: a pull-based watcher on the VM (no backup + migration steps) and a self-hosted runner
  on the VM (takes the resources of 1 OCPU and puts CI on production).
- Verified in a sandbox: shellcheck, actionlint, `deploy.sh` against a temp git repo with a fake
  `docker` (full deploy, stale, docs-only, docs-only with an unhealthy API, missing key, bad or
  foreign SHA, lock, pull failure, rollback, re-exec), and the forced command through a REAL sshd
  (valid SHA, any other command refused, no shell, wrong host key refused).
- Verified live (owner): the key refuses everything but a SHA (`hello` -> "Refused: expected a
  40-character commit SHA."), the environment `production` is limited to `main`, the four secrets
  are set, the `deploy` job is green, `ssh-entry.sh` has the exec bit on the VM.
- Found on the way: Windows `ssh-keygen` keys and a value pasted into the GitHub form can carry
  CRLF, and Linux ssh then fails with "error in libcrypto" (reproduced), so the job strips `\r`;
  Windows `ssh-keyscan` fails with "unsupported KEX method" (the host key line is taken on the VM);
  a manual key test needs `-o IdentitiesOnly=yes`, else ssh offers another key and opens a shell.
- Still to watch: what the log of the first docs-only push shows (it should say "No runtime
  changes ... nothing restarted"); the first real queue (two quick pushes in a row); port 22 from
  GitHub runners works today, a fail2ban ban of a runner IP after failed attempts is possible.
- Next to do by hand when needed: a new variable in `deploy/env.prod.example` needs the same line
  in `/opt/agent-hub/.env` on the VM before the deploy of that commit passes.

## Stage 15c: data pages of the site (DONE: public at https://agent-hub-ua.duckdns.org)
Launch 2026-12-22 (by the owner): reserved public IP, DuckDNS, 80/443 open in the Security List
(no iptables change was needed), profiles `telegram,discord,web`, Let's Encrypt certificate
obtained. Both ports answered from the owner's PC. Confirmed by the owner: everything opens on a
phone, /help shows the new links (so the new image runs on the VM). Memory at rest (docker stats):
web 46 MiB, caddy 15 MiB. The `deploy` job is green (confirmed by
the owner, 2026-12-22).
/help of both bots and the README link to the site and /help
says "Powered by Нехай Щастить" (`SITE_URL`, `POWERED_BY` in `bots/common/constants.py`; a new
domain needs a code change).
- ONE site, three parts: the REST API; data pages (15c, public, no login); the chat with the agent
  (16a, a page of the same site, login). Decided at the start of 16a: the chat
  stays in `app/web` (see "Assistant platform plan").
- The platform is called **agent-hub**. The site name is `SITE_NAME` in `app/web/constants.py`, the
  address is `SITE_HOST` in `.env` (empty = a local run). The bots keep their `UAWOWRANKING_*` names.
- URLs: `/` (the platform + a WoW card), `/wow/guilds`, `/wow/rank`, `/wow/tournament`, `/wow/uwf`,
  `/health`. Language: English (decided; the strings are in the templates, so a translation later
  means editing templates).

What was built (commits: refactor, feat(web) skeleton, feat(web) pages, chore(deploy), docs):
- `app/clients/`: `ApiClient` + `ApiError` moved out of `app/bots/common` with the API paths, the
  timeout and `BaseClientSettings` (the `API_URL` setting). `BaseBotSettings` subclasses it.
  `ApiError` now carries `status_code` and `detail` (the sentence the API gives with a 404/422).
- `app/web/`: FastAPI + Jinja2 (autoescape on) + htmx 2.0.11 (one file in `static/`, taken from the
  npm registry, its integrity checked against the registry) + handwritten `site.css` (light/dark).
  GET only, no API key, no database. Dependency added: `jinja2` only (pyproject + uv.lock).
- The server always renders the WHOLE page; htmx swaps a part (`hx-select` + `hx-target`), forms
  are plain GET forms. So no partial templates, and every page works without JavaScript.
- `cache.py` `CachedApi`: TTL 30 s, at most 256 entries (LRU), only good answers kept, per process,
  no single-flight (two visitors at the same moment may both reach the API).
- `forms.py`: every query string is checked before it reaches the API and the cache; a wrong
  value becomes a sentence (the API is not asked). The 404/422 sentence of the API is shown.
- Guilds: raid tabs (newest first) + a search box that filters the progress table INSIDE the web
  app (no API change; a guild without a progress row cannot be found; the place number stays the
  place in the whole ranking) + polling `every 60s` of the table only.
- Rank: top, class, spec and role (checkboxes, see "/rank multi-select"), rating from, guilds (text, as in the
  bots: `all`, names with commas, `none`). Tournament: format + top. UWF: results / champions /
  statistics, filter by expansion (the same rules as the bots; logic in `app/web/uwf.py`).
- Security headers on every answer (nosniff, X-Frame-Options DENY, Referrer-Policy); Caddy adds
  HSTS (1 year). No CSP yet. No rate limit: the cache is the only guard against a crowd.

Decisions that changed against the agreed plan:
- "Updated X ago" is only on `/wow/guilds`: only `RaidProgressRead` has `updated_at` (the owner
  chose not to add it to ranking/tournament; they show the season name instead).
- The guild-search API parameter (old step 4) was dropped: the search is a filter in the web app.
- The web app has its OWN copies of `TOURNAMENT_GUILD`, `RANK_DEFAULT_MIN_SCORE`, `all`/`none`,
  the marker and the project links (it must not import `app.bots`);
  `tests/web/test_site_rules.py` fails when they drift from the bots' constants. The same file
  checks that importing the site does not load `app.core.config`, `app.core.database` or sqlalchemy.

Deploy (separate commit):
- `docker-compose.prod.yml`: services `web` and `caddy`, BOTH in the profile `web` (nothing is
  published until the owner adds `web` to `COMPOSE_PROFILES`). `caddy` publishes 80 and 443, its
  certificates live in the volume `caddy_data`. `deploy/Caddyfile` reads `SITE_HOST`; compose gives
  Caddy `localhost` when it is empty (an empty value made Caddy crash with a confusing error).
- `SITE_HOST=` was added to `deploy/env.prod.example`. `deploy/deploy.sh` requires every variable of
  that file in the `.env` on the VM, so the line MUST be added there BEFORE this version is
  deployed (DEPLOY.md, section 9.0), otherwise the deploy job is red.
- Runbook: docs/DEPLOY.md, section 9 (DuckDNS, the reserved IP, the VCN rules, iptables only if it turns out
  to be needed (Docker-published ports normally bypass INPUT; untested on this VM), switch on, switch off). Rejected options and the reasons: Cloudflare Tunnel (a stable address needs a
  domain), a certificate on the bare IP (short-lived, new in Caddy, untried).

Verified in the sandbox: ruff, ruff format, mypy, 419 tests on a real Postgres 16 (the pages over
a faked API and over the real one), the site started with uvicorn (pages, static, error page,
headers), `deploy/Caddyfile` with Caddy 2.6.2 (the Ubuntu package; production runs `caddy:2`,
newer), the compose file parsed as YAML.
NOT verified (no Docker, no browser, no internet access to the VM): `docker compose config` and a
real start of the stack, htmx in a real browser, the look on a phone, the Let's Encrypt
certificate, the Oracle firewall steps, the memory of web + caddy (an estimate: about 100 MiB
together; compare with `docker stats` after a day).

To watch: `deploy.sh` waits only for the API, so a broken `web` does not turn the deploy red (look
at `docker compose ps`); DuckDNS downtime (forum reports, not measured; the bots do not depend on
it, certificates renew ahead of time); the public IP must be a RESERVED one.

### 15c polish (the owner's feedback after testing; BUILT as agreed, waiting for the owner's check)
Verified in the sandbox: ruff, ruff format, mypy, 430 tests on a real Postgres 16, `rank.js` run
against the real rendered page in jsdom (class change: the spec list, disabled state, reset of the
spec). NOT verified: htmx in a real browser, how it LOOKS (colours, the 2x2 layout, the pager), a phone.
1. /wow/tournament: with 4 blocks the grid is `cards cards-4` = 2x2 (one column under 36rem); with
   3 blocks it stays one row. The row text (name, spec + class) has the colour of the class.
2. (Selects replaced later, see "/rank multi-select".) /wow/rank: Spec is a `<select>` rendered for the chosen class (disabled without a class).
   `static/rank.js` (the FIRST own JS of the project, ~20 lines, no dependencies) rebuilds it when the
   class changes, from `data-specs` (all classes and their specs, a SINGLE-quoted attribute: `tojson`
   does not escape double quotes, a double-quoted attribute would break). Without JS the form still
   works (press "Show"). Ranking rows and the name get the class colour. A "Reset" link (a plain link,
   the form is not swapped by htmx, so the fields reset with a full load).
3. /wow/guilds: `GUILDS_PAGE_SIZE = 20`, `?page=N` (a page beyond the end is the last one, a wrong
   value is page 1), `?all=1` shows everything, "Show by pages" goes back. The search filters first,
   then the pages; a search keeps `all`; changing the raid or the search starts at page 1. The poll
   asks for the page the visitor is on. The place number stays the place in the whole ranking.
   The URLs are built in Python (`guilds_url`), not in the template.
4. /wow/uwf: ONE table for all seasons (one header, a header row per season), so the columns line up.
   An unknown progress or pulls is an en dash. The missing progress of the older seasons is a data
   gap (the owner fills it by hand), not a bug.
5. Class colours: `site.css` has a variable and a rule per class (`.c-<slug>`, the slug comes from
   `class_css` in templating.py); `tests/web/test_site_rules.py` fails when a class has no rule.
   Dark theme: the exact Blizzard values (RAID_CLASS_COLORS; verified on warcraft.wiki.gg for DK,
   DH, Druid, Evoker, Hunter, Priest; the rest are the standard values, a difference of 1 in one
   channel is invisible). Contrast against the dark background is 3.1 (DK), 3.3 (DH), 3.8 (Shaman),
   the rest are above 4.5; bold text compensates. Light theme: darkened variants (contrast >= 4.5).
6. The rest of the front end (a nicer look) is later and not a priority.
7. UWF `champions` is a MEDAL TABLE on the site AND in both bots (BUILT; the owner asked for it after the
   browser check). `app/modules/wow/uwf_views.py` (pure, no database, shared by the site and both bots,
   it replaced three copies of the old rule): `guild_places`, `medal_table`, `statistics`. The medal
   table lists EVERY guild that finished in the top 3 at least once (decided by the owner), sorted by
   gold, then silver, then bronze, then name (the old tie-break by the mean place is gone). Statistics
   (also changed by the owner): the best place first, then the MOST entries (descending: our reading of
   the request), then the name; the columns are now "Best place, Cutting Edges" (shown as "Entries" until Dec 2026) in that order, also in the
   bots' lines (`best place: 1, cutting edges: 2`). The view parameter is still `champions`; the bots' help
   says "a medal table". Site: `# | Guild | 🥇 1st | 🥈 2nd | 🥉 3rd`, zero is a dash. Bots: one line
   `1. Guild - 🥇 8 · 🥈 2 · 🥉 0` (`medals_text` in `bots/common/helpers.py`, zeros shown). The medals are
   constants in `modules/wow/constants.py` (`GOLD_MEDAL`, ...). Verified: 435 tests, ruff, mypy.

### Backlog noted by the owner (separate tasks, each in its own chat; none is agreed or built)
- Investigate the sync (the next chat). (a) Did raider.io block or throttle us: the worker logs and
  `sync_runs`. Run `docker compose ...` ONLY from `/opt/agent-hub` (from the home directory the
  command prints "no configuration file", and a grep on it shows nothing: this already happened).
  (b) CLOSED, see "Characters missing from the ranking". The question was why a character is missing: the owner's character Eldruin (eu Tarren Mill)
  must be in the top 30 and is not. The owner gave a list of 26 characters to check in the DB
  (eu: Summernight, Áldaföðr, Eldruin, Hvatmóðr, Pilara, Arkdk, Arkdru, Happychad, Blackoutt, Kodidh,
  Kodibrew, Mdsl, Loudbass, Ròguè, Brewdrama, Zelyawl, Zelyapump of Tarren Mill; Innervoice, Failder,
  Gouma, Mozartclap, Mozartdh, Oscutter of Silvermoon; Yomikade of Ravencrest; Yleni of Twisting Nether;
  Velodh of Terokkar). (c) A script that finds gaps (tracked characters without a score row, never
  synced, `missing_since`, stale `updated_at`). Facts for the start: the character queue is
  refreshed in batches (`CHARACTERS_BATCH_LIMIT`); a private or failing profile moves to the back
  of the queue; a character unknown to raider.io gets `missing_since`; `GET /sync-runs` lists runs.
  First look at the VM log (2026-12-21): run 27 `success (19219 ok, 0 failed)` with 63 private profiles,
  runs 28 (cutoffs) and 29 (105 guilds) ok. NB: the grep `429|403` also matched the milliseconds of the
  timestamps (`05:03:35,429`), use `" 429 "` or `status 429`-like patterns. One character shows
  `missing on raider.io` with an odd name (`Napling-242948563`, eu silvermoon).
- (DONE, see "Site header and public API") SITE HEADER with three links (the owner's idea): the home page (later the chat with the agent,
  stage 16a), the data pages (what exists now, `/wow/...`), and the API docs generated by FastAPI,
  open to everybody but with sensible limits. To design: today the API is internal (Caddy proxies
  only the site), so this changes the "API is not public" decision. To settle: which endpoints are
  public (write endpoints need a key already; `/sync-runs` is diagnostics), a rate limit (there is
  none; a new dependency needs the owner's approval), how Caddy routes `/docs`. The chat link has
  nowhere to lead before 16a.
- VOICE (a far-future idea, only recorded): the owner has many recordings of his girlfriend's voice,
  and both of them want to digitize it, with her intonation. Goal: a real-time voice conversation
  with the agent (like voice mode in chat apps) with a choice of this voice. To settle then: her
  consent covers where the recordings and the model live and who may use the voice (private module,
  never public); the data terms of any cloud service; where real-time synthesis can run (very
  unlikely on the current 1 OCPU VM). The recordings never go into the repo.
- All raids in `/guilds`: DONE, see "All UWF raids in /guilds".
- UWF history filled automatically (the owner adds full clears by hand today; not designed). The
  owner's condition: a kill made after the end of the raid's season (next season, awakened raids)
  must not count, so the season start, the season end and the date of the first kill are needed.
  Leads, NOT checked live: `raiding/static-data?expansion_id=N` has `starts`/`ends` per region for
  each raid; `/guilds/boss-kill` (guild, raid, boss, difficulty) has `kill.defeatedAt`; awakened
  raids have their own slugs. To check: that `ends` is the end of the season, that old kills are
  returned, where pulls and world rank come from. Its own chat.
- /rank checkbox filters (API + site): see "/rank multi-select". The bots keep one class / spec /
  role (owner's choice).
- /rank filter, guilds: no free text. A list to pick from by click, filtered while typing
  (JavaScript) and browsable without typing; sorted by the guilds' raid progress; 5 visible at a
  time. To settle: which raid's progress sorts it, where guilds without progress go, the bots.
- Help texts: DONE for both bots. Open: the same line in the site footer (not decided); when the
  agent exists (stage 16), explain how to use the bot without commands.

## /rank multi-select (DONE, pushed and confirmed by the owner, 2026-12-25)
- `class_name`, `spec`, `role` of `GET /characters/ranking` are repeatable. Values of one filter
  mean "any"; the filters narrow each other. A spec is `Class:Spec` (bare name only with one
  class); a class without a chosen spec takes part with all its specs. `role=all` = no filter.
- Sorted by the BEST of the matching scores (no spec or role: overall). The weekly gain uses the
  same expression on the history. Logic: `rank_filters.py` (pure), SQL: `ranking._score_of`.
- Site order: classes, specs, roles (this replaced "roles first"). All specs are in the HTML,
  `rank.js` shows those of the chosen classes and disables roles that nothing chosen has.
- Bots: unchanged behaviour, they send one value. Telegram could get `class=mage,warrior`;
  Discord slash commands would need their own design.
- Not measured: speed of the multi-column sort (the index serves only a plain `score_all`).

## Site header and public API (DONE, checked by the owner in production, Dec 2026)
- Header: main row Home (`/`, later the chat) / WoW (`/wow`) / API (`/api`) on every page; the WoW
  row (Guilds, Rank, Tournament, UWF) only under `/wow/`. `/wow` is a temporary redirect (307) to
  `/wow/guilds`; a real overview page can take the address later.
- The API is now PUBLIC and read-only under `/api` (this replaces "the API is NOT public" of 15b).
  Caddy redirects `/api` to `/api/docs` and strips the prefix. The rules are in the app
  (`app/core/public_api.py`): a request with `X-Forwarded-For` (set by Caddy) is GET/HEAD only,
  gets 404 for `/sync-runs` and is limited to 60 a minute per address (in memory, one process;
  each IPv6 address counts alone). Requests from the bots and the site are not restricted.
  No new dependency, no new setting.
- `deploy.sh` recreates `caddy` when the Caddyfile differs from the one in the container.
- Without Caddy (local run) the `API` link is a 404.
- Known: a URL with a trailing slash (`/api/guilds/`) is redirected without the `/api` prefix.
- A rollback to an older image would expose that API without the rules (docs/DEPLOY.md, 9.4).
- Verified: ruff, mypy, 473 tests (also on the owner's machine), shellcheck, API + site behind
  Caddy 2.6.2; in production the owner checked the status codes (docs 200, sync-runs 404, POST
  405) and the site.

## All UWF raids in /guilds (DONE: deployed, backfilled and checked by the owner on the site, 2026-12-24)
- `RAIDS` (raids.py): one raid per UWF season, Vault of the Incarnates to The Venomous Abyss (the
  current one, last), each with its season end per region (from `raiding/static-data`). Awakened
  and small raids are left out. `guilds/profile` needs the raid slugs in the fields to answer for
  old raids.
- Manaforge Omega ends with the Midnight pre-patch (EU 2026-01-21 04:00, US 2026-01-20 15:00 UTC),
  not with raider.io's `ends` (the Midnight launch). The hours are the weekly reset (our assumption).
- World rank of a finished raid: stored as raider.io gives it, even when the guild has later kills
  (owner's choice: filled fields over exact order). It can rank a guild above one that was stronger
  within the season, only among equal progress.
- Worker (`sync_raid_progress`): the current raid only, nothing after its season ends.
- `scripts/backfill_raid_history.py`: finished raids, once. Counts only kills with
  `raid_encounters` `defeatedAt` before the season end (mythic, else heroic, else normal); never
  changes an existing row, so the owner's manual corrections stay. Run it again for new guilds, failures and after a season
  ends. Kills between the last worker run and the season end are not added to an existing row.
- The rows synced without the cut-off were deleted once (local and prod) before the backfill.
  Never delete them in bulk again: it would drop the manual corrections.
- Manual corrections of the CURRENT raid are still overwritten by the worker.
- Owner's example: Nehai Shchastyt, Aberrus rank is 1619 on raider.io, 1244 in fact; fix by hand.
- Prod backfill: 105/105 guilds ok.
- Guild names repeat across realms ("Nehai Shchastyt" is in Tarren Mill and Howling Fjord): in
  manual SQL filter by `guilds.id`, after checking it with a SELECT.

## Editing the production database by hand
Postgres publishes no port. An SSH tunnel to the container IP works from the host
(`docker inspect` of `docker compose ps -q postgres`; the IP can change when the container is
recreated). Run `deploy/backup.sh` first. Not tried by the owner yet.

## Discord /rank guild autocomplete (BUILT, waiting for the owner's check on a live server)
- Suggestions for the last name of the comma-separated `guilds` line; a choice replaces the whole
  line. Same order as the site (`guild_options.py`), `none` first, chosen names left out.
  Code: `app/bots/discord_bot/guild_suggestions.py`; the list is cached for 5 minutes.
- Choice name = value, so no progress or realms in the list: the label must not leak into the
  text if the field is edited.
- Discord limit: a choice value is at most 100 characters (the option itself takes 200). A
  suggestion that would be longer is not shown; the name can still be typed by hand.
- Not verified: the Discord client itself (editing the field after a choice, the first answer
  within 3 seconds with a cold cache).
- Telegram has no autocomplete for arguments: unchanged.

## Assistant platform plan (agreed in stage 15, refined and approved at the start of 16a, 2026-12-25)
- Three layers: REST API (the single data contract) / orchestrator (separate service,
  `app/orchestrator/`, own config.py + constants.py, ONE agent on Pydantic AI) / channels (Discord,
  Telegram, web: adapters without their own LLM). The product is a personal assistant; WoW is
  its first module. The system prompt is assembled from the descriptions of the modules.
- Two paths. Slash commands go straight to the API, no LLM, for everybody. Free text goes to the
  orchestrator and works only for an allowlist (the owner and a few friends, mapped to internal
  users): Discord free text in DMs only, in servers only an @mention; Telegram: private chat.
- WoW = 4 read-only tools over `ApiClient` (wow_guilds, wow_rank, wow_tournament, wow_uwf;
  signatures like the slash commands), not a sub-agent. No sub-agents, no MCP until needed.
- ONE model call per turn: the model only picks the tool and its arguments; our code renders the
  table and the short caption (this replaces "the LLM adds a short text"). The model does not see
  or comment on the data. A compact summary of the call goes to the history, for follow-ups.
- Models: OpenAI-compatible interface, switch = base_url + model + key in config. Primary: Groq,
  fallback: Cloudflare Workers AI (both gpt-oss-120b to start with). Gemini is NOT enabled. Dev may
  use a local Qwen (Ollama); no local model on the VM. Private data never goes to a cloud model.
  Enable Zero Data Retention in the Groq console.
- The chat stays in `app/web`: it does not touch the database, it calls the orchestrator and renders
  tables with Jinja (autoescape). The orchestrator is not published by Caddy. Details of steps 2-5:
  "Approaches of steps 2-5" below (they replace the SSE, `user_identities` and tool-call log of the
  first version of this plan).
- New dependency approved: `pydantic-ai-slim[openai]` (2.x, brings `openai>=3`). Nothing else.
- API calls do not use the memory or instructions of consumer chat accounts; personalization =
  our own per-user settings injected into the prompt.

### Free tiers, checked 2026-12-25 (they change often: check again before relying on them)
- Groq Free: 10 RPM, 100 requests/day, 8K TPM, 200K tokens/day PER MODEL (official rate-limit
  page; many reviews still show the old 30 / 1000). No training on data without permission.
- Cloudflare Workers AI: 10,000 neurons/day (about 110 calls of 2000 in + 400 out tokens of
  gpt-oss-120b, an estimate). No training on Workers AI content.
- Gemini free: data is used to improve Google products and may be read by people; only paid
  services are allowed for users in the EEA / Switzerland / UK (seen in an archived 2025 text).
- Not checked: tool calling of these models with Ukrainian phrases (the eval of step 1).

### Step 1: agent + 4 tools (DONE, pushed 2026-12-25)
- `app/orchestrator/`: `config.py` (`ORCHESTRATOR_LLM_API_KEY` required, `_BASE_URL` and `_MODEL`
  default to Groq gpt-oss-120b), `constants.py`, `llm.py`, `agent.py` (`build_agent`, `run_turn`),
  `modules/__init__.py` (`AssistantModule`), `modules/wow.py`. No database, no HTTP service yet.
  Pydantic AI 2.84.0, openai 3.76.1.
- Decisions (approved by the owner): the tools execute NOTHING, they check the arguments and return
  a request dataclass (`GuildsRequest`, `RankRequest`, `TournamentRequest`, `UwfRequest`); step 3
  calls `ApiClient` with it. They are Pydantic AI output functions, so the run ends after one model
  call. `retries=0`: wrong arguments give `Rejected` (our sentence), no second call. No fitting
  tool = the model's own text (told never to state game data: not a guarantee). `wow_rank` takes
  LISTS of classes, specs, roles (the API can), unlike the slash commands.
- Errors of the provider (`ModelAPIError`) are not caught in `run_turn`: the fallback is step 3.
  `TurnResult` carries input/output tokens for the limits.
- `scripts/eval_agent.py` + `eval_cases.py`: 21 phrases, one request each, 12 s apart.
- First eval on Groq gpt-oss-120b: 18/21, about 500-1050 input and 45-230 output tokens a phrase.
  Fixed after it (eval NOT rerun): arguments with a default accept null (Groq rejected the whole
  call, HTTP 400), Ukrainian raid spellings in the description ("Андермайн" became an invented
  "Undermaiden"), a role only when the user names it.
- Second eval: 19/21 (null error gone). The Ukrainian hint did not help "Андермайн", so `raid` is
  now an enum in the schema; the first 3 phrases then passed on 120b, "Андермайн" among them.
- gpt-oss-20b: 18/21, and its mistakes are SILENT wrong answers: another raid for "Андермайн" (the
  enum makes it pick a valid slug), an invented guild "Retrievers", a lost expansion filter.
  Known limitation, not tuned on purpose: "ретри паладіни" may lose the spec (all paladins).
- For step 3: a value outside the schema makes Groq answer HTTP 400 `tool_use_failed`
  (`ModelHTTPError`). It is the model's mistake, not an outage: show `NOT_UNDERSTOOD` and decide
  there whether the fallback model should try.
- For step 5: set `PYDANTIC_AI_NO_VERSION_CHECK=1` (the library otherwise checks for updates).
- For step 3: the tournament guild is a constant of the bots and the site, the orchestrator has no
  copy yet (it must not import `app.bots`). `wow_guilds` checks raids against `raids.py`.
- For step 4: the `Rejected` sentences are English (like all bot and site texts).
- For step 5: the variables are in `.env.example` only. Add them to `deploy/env.prod.example` AND
  to the VM's `.env` together (deploy.sh requires every variable of that file). The dependency is
  already in the prod image. All runtime dependencies resolve to aarch64 wheels (dry run).

### Step 2: database (DONE, checked and committed by the owner, 2026-12-25)
- Migration `07c6e4dc0c64` (autogenerate, nothing added by hand): `users.is_admin`, `login_codes`,
  `web_sessions`, `conversations`, `messages`. CHECKs: channel (`web`, `discord`, `telegram`), role
  (`user`, `assistant`), `tokens >= 0`, `tool_args` only with `tool_name`. `tool_args` uses
  `none_as_null` (None is SQL NULL). `tokens` is one number: step 3 stores input + output.
- `auth.service.create_login_code`: 16 random bytes (22 characters), 10 minutes, SHA-256 only,
  refuses a blocked user; `--admin` sets the flag, without it the flag is not touched. Older unused
  codes stay valid until they expire. A name shared with an API key is the same user.
- `scripts.invite <name> [--admin]`. Using a code and sessions (30 days) are step 3.
- `allowed_values` (the CHECK helper) moved from wow/models.py to `core/database.py`.
- Owner (Windows, local database): upgrade, `alembic check`, ruff, mypy, 584 tests, `scripts.invite`.
  Production after the push: not checked yet.
- Verified in the sandbox: ruff, mypy, 584 tests on a real Postgres 16, upgrade / downgrade /
  upgrade over an existing user, `alembic check` clean.

### Approaches of steps 2-5 (all approved by the owner, 2026-12-25; step 2 built)

**Step 2, database**
- `modules/auth`: `login_codes` (user_id, code_hash, expires_at, used_at), `web_sessions` (user_id,
  token_hash, expires_at, revoked_at), column `users.is_admin`.
- New `modules/assistant`: `conversations` (user_id, channel, created_at), `messages`
  (conversation_id, role, content, tool_name, tool_args JSONB, model, tokens). No `tool_calls`
  table (at most one call per turn). `user_identities` is postponed to 16b.
- `scripts.invite <name> [--admin]` prints a one-time code (random, about 22 characters, 10 min);
  a session lives 30 days; only SHA-256 hashes are stored. Chat access = having a code;
  `users.is_active = false` also blocks existing sessions.
- The agent core stays without a database.

**Step 3, service**
- `POST /login` (code -> session token), `POST /logout`, `POST /chat` (phrase + conversation_id),
  `/health`. Plain JSON, NOT SSE: one model call and code-rendered tables leave nothing to stream.
- A turn: session and limits -> model with the last 3 turns (a tool turn = a short summary of the
  call, no data) -> `ApiClient` -> save -> return the reply type and data.
- Limits for a user: 5 requests a minute and 10 a day, counted in `messages`. An admin has none of
  our limits (the Groq quota of 100 a day is shared by everybody).
- `FallbackModel` on a provider error: Groq gpt-oss-120b -> Cloudflare -> Groq gpt-oss-20b (last,
  as the weakest; same Groq key, its own quota). A link without its key is skipped. With a
  fallback, no HTTP retries. No separate tool-call cap. Cloudflare is not evaluated yet: run the
  eval on it. Everything exhausted = "the limit for today is over"; `/wow/...` and the bot commands
  need no model.
- Groq free plan (docs, 2026-12-25): each model 10 RPM, 100 RPD, 8K TPM, 200K TPD, counted per
  organization. The real numbers are on console.groq.com/settings/limits.

**Step 4, web**
- `/login`; the session token in an `HttpOnly`, `SameSite=Strict` cookie (`Secure` in production).
  `/` is the chat for a logged-in user, else the current home page with a link to log in.
- "What I can do": example phrases; a click only fills the field.
- The tables of the `/wow/...` pages move into shared macros (no change of the look).
- The answer says what was understood (raid, class, guild, expansion): a wrong pick is visible.
- The history on screen lasts until a reload; then a new conversation. htmx appends the answers.
- A plain HTML form parsed with `parse_qs` (no python-multipart). CSRF: SameSite=Strict + an
  `Origin` check on every POST.
- With `ORCHESTRATOR_URL` empty the site hides the login and the chat (steps 2-4 reach production
  before step 5). A line on the chat page: the texts go to cloud models and are stored.

**Step 5, deploy**
- Service `orchestrator` (same image, profile `assistant`, no ports; database, `API_URL`, model
  keys). `web` gets only `ORCHESTRATOR_URL`. `mem_limit` 256 MB (estimate, check `docker stats`).
- Healthcheck `/health`; `deploy.sh` waits for it when the profile is on.
- Order: new variables into the VM's `.env` BEFORE the push -> deploy -> enable `assistant` and set
  `ORCHESTRATOR_URL` -> `scripts.invite <name> --admin`. DEPLOY.md: keys, on, codes, off.

### Step 3: service (DONE, checked by the owner on real Groq and pushed)
- Run: `uv run uvicorn app.orchestrator.main:app --port 8002` (needs the database, the running
  REST API at `API_URL`, `ORCHESTRATOR_LLM_API_KEY`). No new dependency, no migration.
- Files: `app/orchestrator/` main.py, router.py, schemas.py, chat.py (use cases, they commit),
  history.py, modules/wow_data.py (request -> ApiClient); `app/modules/assistant/service.py`;
  codes and sessions in `app/modules/auth/service.py`.
- `POST /login` `{code}` -> `{token}`; the token goes in `Authorization: Bearer`. `POST /logout`
  (204 always). `POST /chat` `{message, conversation_id?}` -> `{conversation_id, kind, text, tool,
  args, data}`, `kind` = `tool` | `text` | `rejected`. Errors (`detail` is a sentence): 401, 404
  (not your conversation), 422, 429 (your limit, or every model answered 429), 503 (no model),
  502 (our API failed). `channel` is always `web` (16b will pass others).
- UWF: `data` is the WHOLE history; step 4 applies `args` (view, expansion, season).
- Limits (not for admins): 5 in a minute, 10 in a sliding 24 h. The question is committed before
  the model call, under a lock on the `users` row, so a failed turn counts too.
- Fallback: Groq 120b -> Cloudflare -> Groq 20b, no HTTP retries. BOTH fallbacks only while
  `ORCHESTRATOR_LLM_BASE_URL` is the default (another URL, e.g. Ollama, never reaches a cloud).
  `tool_use_failed` does NOT fall back: the user gets `NOT_UNDERSTOOD`.
- New variables (in `.env.example` only): `ORCHESTRATOR_CLOUDFLARE_ACCOUNT_ID`,
  `ORCHESTRATOR_CLOUDFLARE_API_TOKEN`, `ORCHESTRATOR_LLM_BACKUP_MODEL`. Step 5 adds them to
  `deploy/env.prod.example` and the VM.
- History: the last 3 finished turns; a tool turn is `(Shown to the user: <tool> {args})`.
- Failed turns keep no token count.
- First live check on Groq (owner): tools are called, but a follow-up dropped the earlier filter
  ("топ воїнів" then "і тільки танків" lost the class). A sentence about refinements was added to
  `BASE_INSTRUCTIONS`; confirmed on live Groq (the class is kept by "only tanks", a new question
  drops the old filters). The eval was not rerun after this change of the instructions.
- In the Windows console Cyrillic input is echoed as `?`; the stored text is intact.
- For step 4: the worst case of a turn is about 90 s (3 models x 30 s) plus our API, so the site
  needs a longer timeout than `API_TIMEOUT_SECONDS`.
- Verified in the sandbox: ruff, mypy, 618 tests on a real Postgres 16, `alembic check` clean, a
  smoke run of the three processes with a FAKE model server.
- NOT verified: real Cloudflare (URL, model name, tool calls; the status of an exhausted quota is
  assumed to be 429), the fallback between real providers, the real shape of Groq's
  `tool_use_failed`. No imitation of the history summary was seen in the short live check. The eval
  runs without history; to run it on Cloudflare set `ORCHESTRATOR_LLM_*` to Cloudflare for that run.

### Step 4: web (BUILT; login, reuse of a code and logout checked by the owner in a browser)
- New setting of the site: `ORCHESTRATOR_URL` (empty: no login, no chat, the site looks as before).
  No new dependency, no migration.
- Files: `app/clients/orchestrator.py` (OrchestratorClient, OrchestratorError; reuses the schemas
  of the service), `app/web/chat.py` (routes `GET/POST /login`, `POST /logout`, `POST /chat`),
  `app/web/answers.py` (a reply -> table + "what was understood"), `templates/chat.html`,
  `login.html`, `wow/_tables.html` (macros shared with the `/wow/` pages), `static/chat.js`.
- The tool names moved to `orchestrator/constants.py` (`TOOL_*`), the site uses them.
- A failed turn (429, 503, 502, timeout) is a page with status 200 and a sentence: htmx does not
  swap error statuses. A 401 deletes the cookie and leads to `/login` (`HX-Redirect` for htmx).
- The site does not check the cookie on `GET /`: a dead session shows the chat until the first
  message. No endpoint was added for it.
- Cookie `agent_hub_session`, 30 days. With `SITE_HOST` set it is `Secure` and `Origin` must be
  exactly `https://SITE_HOST`; without it `Origin` must match `Host`. No `Origin` = 403.
- `SameSite=Strict`: after a link from another site the first page looks logged out.
- A POST body is at most 8 KiB. `/login` has no rate limit (codes are 128 random bits).
- The chat shows at most 20 rows of the guild ranking, character ranking, medal table and
  statistics, with a link to the full page (guilds filtered by Cutting Edge or world rank: 50). The tournament (20 per role) and the UWF results are
  not cut.
- The site waits 120 s for the service.
- Verified in the sandbox: ruff, mypy, 662 tests on a real Postgres 16 (one goes site -> real
  orchestrator -> database, with a fake model and API); htmx + chat.js in jsdom (append, the
  conversation id, the disabled field, 429, the redirect of a dead session).
- NOT verified: a real browser, the look (also on a phone), a real model, Caddy in front.
- For step 5: `web` needs `ORCHESTRATOR_URL` in compose and in `deploy/env.prod.example`.

### Quality of the answers (BUILT, the eval on a real model and a browser check are NOT done)
- First live test (all answered by gpt-oss-120b): no "top N"; slang became a guild ("дк",
  "Ankholek") or was lost; no way to ask for one character; no guild filters; "I do not
  understand" instead of "I cannot"; "чому?" showed a table.
- Built (approved): slang lists in the argument descriptions; instructions "never drop a condition"
  and "a question about the answer is answered in text"; new arguments: `limit` (rank, guilds,
  tournament; capped by our code, never by the schema), `character_names`, `guilds`,
  `cutting_edge`, `max_world_rank` (wow_guilds), `guild` (wow_uwf). No new tool, no dependency,
  no migration.
- Guild filters run in the renderer over the whole answer of the API (200 rows at most):
  app/modules/wow/guild_filters.py. Places are those of the whole ranking.
- REST: `/characters/ranking?name=` (repeatable, at most 5, exact name, any case; public).
  A Cyrillic question relies on the model guessing Latin spellings. If that is not enough, the
  next step is fuzzy search (`pg_trgm`, a migration).
- A character search has no row numbers and no link to /wow/rank (that page has no name filter).
- The column "Class" of the ranking tables (chat and /wow/rank) is now "Active spec".
- "What I can do" became "How to use" (templates/_how_to_use.html).
- Eval: 42 phrases, some with a history; `--only <text>`; counts "silently wrong" answers; prints
  text answers (read them); 20 s between phrases. Goal: the old 21 not below 19, no silently wrong
  answer on 120b. No baseline was run for the new phrases: the live test above is the baseline.
  The prompt grew (about 6200 characters of instructions and schemas); watch the printed tokens.
- Evals on gpt-oss-120b: 24 of 42 (14 silently wrong), then 36 of 43 (5 silently wrong) after
  llm.FlatOptionalSchema. Pydantic writes `X | None` as `anyOf`, which the Harmony format renders
  poorly; input tokens went from about 770 to 1350-2400, so the descriptions now arrive.
- After that eval, NOT yet run on a real model: a default number said aloud is no limit; the class
  of a spec is found by the tool; hints for "прот", "ріо" and the world rank (the model took it
  for a row count and asked how many); an example of a refinement in the instructions; new tool
  `wow_cutoffs` (катоф, "0.1"); `best_per_class` in wow_rank and `/characters/ranking`.
- `scripts.eval_agent --cloudflare` on 2026-12-26: 42 of 46, 2 silently wrong, one timeout. The
  first real check of the fallback: its tool calls work. Acceptance stays on Groq.
- After that run, NOT yet run on a real model:
  - History replays a tool turn as the model's own tool call with the result "Shown to the
    user." (history.py), no longer as a text note. The stored text is unchanged; no migration.
  - Names are matched in code (modules/wow/name_search.py, used by `/characters/ranking?name=`):
    as written, else transliterated, else similar (difflib ratio 0.8, the owner's rule). The model
    only passes the name. A similar name is said to be one. Cost and request size are bounded.
  - A class without the asked role (a mage tank) gets a sentence. The eval case that asked for
    it was wrong and now uses a paladin.
- 2026-12-26, later: Cloudflare refused every follow-up turn (400: it wants a string where the
  library sends `content: null` next to a tool call). Fixed in history.py with an empty text;
  checked on the wire only, not on Cloudflare yet. "скільки ріо у Скемі" passed there.
- Groq's daily 100 requests ran out after 14 phrases (13 passed; "Покажи прогрес гільдій у
  рейді" asked which raid, it passed in earlier runs). The quota refills gradually, about one
  request in 14 minutes. The eval now stops there and `--skip N` continues.
- Then the 4 phrases with a history passed 4 of 4 on both Groq and Cloudflare, "і тільки танків"
  included. Still to do: the phrases from `--skip 14` on Groq, and the browser check of the chat
  ("How to use", a Cyrillic name, a refinement, cutoffs, the best of every class).
- Rejected.detail keeps what the provider said; the eval prints it.
- Left as is: a text answer that once invented a raid name.
- 2026-12-27, `--skip 14` on Groq: 28 of 30 passed, then the daily quota ran out; 2 phrases left
  (`--skip 43`). The eval case "прот паліки" is removed: nobody says that word.
- "хто взяв кромку в Андермайні" sometimes got `limit=50` (the maximum, meant as "all of them").
  Fixed in code, the prompt is unchanged: a guild list filtered by Cutting Edge or world rank
  shows up to 50 rows by default (the unfiltered one 20), and `wow_guilds` treats 50 there as no
  limit. Eval of 2026-12-27 after this: the Undermine phrase passed, a full run passed 42 of 45
  with 0 silently wrong and stopped on the daily quota (Groq: 100 requests a day); the last 3
  were not run (`--skip 42`).
- Open: some text refusals state wrong facts, and the eval does not see it (it only checks that
  the answer is text): "no data about players' realms" (the database has `realm_slug`, the tool
  has no filter), "the database cannot tell melee from ranged DPS" (the tournament splits them),
  "players of the whole world" (only Ukrainian ones are tracked).
- The assistant was switched on before these checks were finished.

- 2026-12-28, the 3 phrases that failed in the full run had passed it the day before with the same
  prompt: they are unstable. Baseline on Cloudflare, 5 runs each: rank 5/5, "історія UWF" 5/5,
  "покажи турнір" 4/5 (`four_roles`). Three argument descriptions changed in modules/wow.py
  (no number = no `limit`; `four_roles` only on request; `results` covers "історія").
  After the change (Cloudflare): "покажи турнір" 10/10, "історія UWF" and 5 neighbour cases
  passed, the rank phrase still gave `limit=10`. Its description then got back "default 20" and
  says that "топ" alone is not a number. With this wording: rank 10/10, "топ 10 анхолі" passed.
  The 3 phrases are treated as fixed on Cloudflare; a full run on Groq is still to be done.
  Causes are guesses from the descriptions.

### Step 5: deploy (DONE, switched on on the VM 2026-12-27)
- Compose service `orchestrator`: profile `assistant`, no ports, database + `API_URL` + model
  settings, `PYDANTIC_AI_NO_VERSION_CHECK=1`, healthcheck, `mem_limit` 256m. `web` gets
  `ORCHESTRATOR_URL` and does not depend on the service.
- Required in the VM's `.env` BEFORE the push (empty is fine): `ORCHESTRATOR_LLM_API_KEY`,
  `ORCHESTRATOR_CLOUDFLARE_ACCOUNT_ID`, `ORCHESTRATOR_CLOUDFLARE_API_TOKEN`, `ORCHESTRATOR_URL`.
- `deploy.sh` waits for the orchestrator too when the profile is on. A docs-only deploy still
  checks the API only. Runbook: docs/DEPLOY.md, section 10.
- Verified in the sandbox: ruff, mypy, 743 tests on a real Postgres 16, `alembic check`,
  shellcheck of deploy.sh, `docker compose config`, deploy.sh with a fake `docker`, the service
  started with the empty values compose passes. RSS on x86_64: about 137 MiB after start, 146 MiB
  after a failed turn.
- On the VM (image b692535): all services up, orchestrator healthy, login with an invite code and a
  few questions on the site answered. `docker stats` soon after the start: orchestrator 119.6 MiB of
  256 (47%), web 46.7, api 66.8, telegram 159.9 of 384. VM: 1.4 of 5.8 GiB used, 4.4 available,
  swap unused. `mem_limit` stays.
- Memory after a day (VM, 2026-12-28, 26 h up, kernel 7.0.0-1020-oracle), `docker stats`:
  orchestrator 240 of 256 MiB, web 230-234 of 256, api 251-255 of 512, telegram 159.7 of 384. No
  restarts, no OOM kills. NOT a leak: `memory.stat` shows 144-188 MiB of `slab_reclaimable`
  (kernel cache the kernel can free) in those three, under 0.4 MiB unreclaimable, and process
  memory (`anon`) of 95 / 45 / 65 MiB. Orchestrator hit its limit 79 times (`memory.events` max)
  and the kernel freed room each time. `mem_limit` stays.
- Guess, NOT proved: the cache comes from the healthcheck that starts a Python every 10 s (the
  worker has ~2 MiB of slab). To judge memory, look at `anon` and `oom_kill`, not `docker stats`
  alone. The orchestrator got no questions during that day.
- shellcheck of the sandbox (newer) warns SC2337 about `grep -q` in a pipe in setup-vm.sh: old
  code, not changed.

### Ideas from the second live test (not built)
- Character search on the site (/wow/rank) and in the bots.
- A favourites list of characters per user (`/rank favorite`), shared by site, Telegram and
  Discord: needs one account over several identities. Its own design chat.

### WoW Forever guilds (direction agreed 2026-12-30/31, version 1 rules agreed, no code)
Today `forever` can only be stored and tracked (game_versions.py): no client is written yet.

Owner's wishes:
- Data and ranks come from raider.io (Warcraft Logs ranks differ a lot).
- Start list: https://wowhub.com.ua/forever/; own additions later through the admin agent.
- Site guilds page: a retail/forever switch on top, default retail, the choice kept in a cookie.
  Same columns as retail, the ruleset (pvp, pve...) instead of the realm; pulls may be open.
- Bots: a version option in the commands, default retail.
- Later for Forever: characters, UWF.

Checked by the owner's requests (guild ATB, eu, pvp):
- API base https://forever.raiderio.com/api/v1. `realm` is the ruleset slug (`pvp` works; wowhub
  links also use normal, rp, pvp-rp), so the identity rule should not need a change.
- One raid slug `tier-forever-1` = 23 bosses (Ony 1, Barrow Deeps 9, Hyjal Summit 13).
- `guilds/profile` accepts `raid_progression,raid_rankings` (not listed in the Forever Swagger),
  but gave 3/23: apparently only ranked kills (the 3 bosses with ranks). The guild page shows
  HS 13/13, BD 8/9 ("Unranked kill" for many). `live-tracking/guild/raid-progress` showed only
  Onyxia killed. `bestPercent` 100 with 0 pulls means no data.
- Public `raiding/raid-rankings` does not exist (404). The site calls
  `/api/guilds/raid-rankings?raid=&difficulty=&region=&realm=&guild=` (internal, per-boss ranks
  of ranked kills only).
- The guild page is behind a Cloudflare challenge: no HTML scraping.
- DECIDED to try, checked 2026-12-31: world ranks from raider.io, raid progress from the Warcraft
  Logs API v2 (client credentials; client made on forever.warcraftlogs.com; token and
  `/api/v2/client` work on both www and forever). Guild ATB = WCL id 835637.
- ATB kills from `reportData.reports(guildID).fights(killType: Kills)` match the raider.io page:
  22 of 23 (21 raid ids equal raider.io `wowEncounterId`, Onyxia is 251084 in WCL, 1084 in
  raider.io). The reports also hold dungeon bosses: count only the raid's encounter list.
- Not checked: finding a WCL guild by name/ruleset (WCL slugs: pvp, normal, roleplay,
  roleplay-pvp), API points per guild, pulls and best %.

Agreed by the owner 2026-12-31:
- Version 1: the guild list from wowhub (one-off, re-runnable script), name/ruleset/world rank
  from raider.io, progress per raid (HS, BD, Ony) from both sources.
- A boss is killed if EITHER raider.io (`live-tracking`, per boss) or WCL confirms it. Skip WCL
  when raider.io already shows all 23. For ranks and other shared values raider.io wins.
- Pulls: raider.io first, WCL only when raider.io has none (`pullCount` 0 = no data). WCL pulls
  come from players' logs and may be incomplete. Not tested yet.
- New secrets in `.env`: `WCL_CLIENT_ID`, `WCL_CLIENT_SECRET`. No new dependencies.
- Next: check the WCL guild lookup by name and ruleset (rp = `roleplay`, pvp-rp =
  `roleplay-pvp`) and the API points per guild, then design the tables and the sync.

Forever table, agreed by the owner 2026-12-31 (replaces "same columns as retail" above):
- One table, no raid tabs, no seasons, no tiers:
  `# | Guild | Ruleset | HS | BD | Ony | ... | World rank | Pulls`. One world rank per guild.
- A new Blizzard raid must become a new column without code or migration: raids and bosses are
  data in the database.
- Pulls = the sum over all bosses of the pulls up to the first kill (unkilled boss: all pulls).
  A killed boss without pull data: show the partial sum with `*` and explain `*` below the table.
- Phone layout is not a priority (bots use embeds; the site may get horizontal scroll later).

Forever tables and sync (approved by the owner and BUILT 2026-12-31, step 1: no site, no bots):
- Probe results: 1000 WCL points/hour; guild lookup 2 points; all reports of ATB (54) 59 points,
  kills only or all pulls alike; 144 of 832 fights were logged twice. Lookup found guilds on `pvp`
  and `normal`; nothing for Varta (roleplay), The Tirisfal Fair (roleplay-pvp), MOTAHKA (us).
  Zones come in two id sets (3001-3003, 3004-3006) plus "Complete Raid" and "Dungeons".
- Tables: `forever_raids`, `forever_bosses`, `forever_boss_wcl_ids`, `forever_pulls`,
  `guild_boss_progress` (raider.io per boss, EMPTY until step 2), `forever_ranks`,
  `guilds.wcl_guild_id`, `guilds.wcl_synced_until`. Raids are merged by zone name, bosses by name.
- `GET /forever/progress`. Jobs: `sync_forever` at 02:50, 13:50, 18:50, 23:50; Sunday 12:45
  forgets the watermarks (full re-read). Logs stop when under 100 points are left in the hour.
- Guild list: `scripts/forever_guilds.txt` (owner's) + wowhub; a region not named is tried eu, us.
- New variables `WCL_CLIENT_ID`, `WCL_CLIENT_SECRET`: add them to the VM's `.env` BEFORE the push.
- After a deploy: `python -m scripts.import_forever --wowhub https://wowhub.com.ua/forever`, then
  `python -m scripts.sync_forever` (repeat hourly until all guilds are read).
- NOT verified on real services: the sync, the boss names of both zone sets being equal (the sync
  script prints bosses per raid: expect HS 13, BD 9, Ony 1), rp / pvp-rp on raider.io, wowhub HTML.
- Step 2: raider.io per boss (`live-tracking/guild/raid-progress`, needs a sample answer of ATB),
  then the site switch and the bots option.

Step 1 in production (run by the owner on the VM, 2026-12-31): deployed, migrated, imported,
synced. wowhub answers 403 to the script: save the page in a browser and pass the file (mounted
with `-v`). 86 of 91 entries stored (not on raider.io: Eternal Vigil, which is there as
"xETERNAL VIGILx", IRONS, Sitis Victoriae, Will or Death, PERUN). Ranks 86/86. Logs 86/86 in one
run, 229 of 1000 points left; 32 guilds found on WCL, 54 not (not checked whether they really
have no logs). Raids: HS 13, BD 9, Ony 1. Guilds with a raider.io rank but not on WCL (for example
BAPTA KOTIB, Molon Labe) are missing from the table until step 2. The table itself (the answer of
`/forever/progress`) is not yet compared with raider.io.

Step 2, raider.io per boss (DONE, run by the owner on the VM, 2026-12-31):
- `sync_forever_bosses`: `live-tracking/guild/raid-progress`, one request per guild, fills
  `guild_boss_progress`. No migration, no new dependency or variable.
- `sync_forever` (sync.py) is the whole run of the worker and the script: raids from WCL, ranks,
  bosses, logs. One raider.io client for ranks and bosses. No logs when the raids cannot be read.
- Bosses are matched by `wowEncounterId`, else by name (Onyxia: 1084, the logs have 251084).
- Stored only with a kill or `pullCount > 0`. A later answer never erases a kill or a pull count.
  `killed_at` = `pullEndedAt` of raider.io (the sync time without it); it is used as a flag only.
- WCL is skipped for a guild only when raider.io has a kill AND pulls for every boss (agreed
  refinement: with a kill but no pulls the logs may still give them).
- Not verified: what `pullCount` counts for a killed boss (assumed: pulls up to the first kill;
  the one sample, ATB's Onyxia, has 1 pull). raider.io showed only Onyxia for ATB, WCL 22 of 23.
- Production run: ranks, bosses and logs `success`, 86/86; 883 of 1000 WCL points left. Molon Labe
  (not on WCL) got 20 bosses, so it has data now.
- Ranked kills of the guild profile (BUILT 2027-01-01): BAPTA KOTIB, O Carpe diem O,
  Third Divisiøn, Forever Green had a world rank but 0 bosses in live-tracking and were not on WCL.
  The ranks request now also asks `raid_encounters:tier-forever-1:normal` (`save_kills`, into
  `guild_boss_progress` without pulls, matched by boss name; no extra request, no migration).
  `sync_forever` reads the WCL raids BEFORE the ranks, so the first run can match the kills.
  It lists ranked kills only (ATB: 3 of 23, as `raid_progression`), so it only adds to the other
  sources. Such a guild shows 0 pulls with `pulls_incomplete`. VERIFIED on production by the
  owner (2027-01-01, image 9cf2527): all four guilds are in `/forever/progress` with one kill each,
  34 guilds in total; the sync showed no "Unknown Forever bosses".
- Not done: `/forever/progress` is not yet compared with raider.io.

Step 3, part 1: the site switch (DONE, confirmed by the owner 2027-01-01).
- `Retail | Forever` above `/wow/guilds`. The links go to `/wow/guilds/version/{version}`, the ONLY
  place that writes the cookie `agent_hub_wow_version` (a year, HttpOnly, Lax, Secure with
  `SITE_HOST`): a polling tab of the other version cannot change the choice.
- Version of a page: `?version=`, else retail when there is `?raid=` (old links), else the cookie.
- Forever: one table (a column per raid from the API, `*` for missing pull data), rulesets shown as
  PvP / PvE / RP / RP-PvP (approved) with the region; search and pages as retail. No API change.
- Not verified: a real browser; that forever.raiderio.com guild links open for names with spaces
  or diacritics.

Step 3, part 2: the ranking (DONE, confirmed 2027-01-01; replaces the order and World rank column
above). Columns BD | HS | Ony (migration c3a8f5d1e6b4).
- ALL Forever guilds, also with 0 kills. Order (`forever.order_key`, approved): per raid BD (the main one, owner 2027-01-01), HS,
  Ony: more kills, then who reached that number first; then the name. No rank on the site.
- Per-raid world ranks are NOT in the raider.io Forever API (only one for the tier). The website's
  `/api/guilds/raid-rankings` has them but Cloudflare blocks scripts: do not bypass it.
- Bug fixed: `pullEndedAt` of raid-progress is the end of the FIRST pull, not the kill. Kill times
  now come from `live-tracking/guild/raid-pulls` (a second request for a guild with kills).
  Migration b7e1c4a9d2f3 clears the stored times: run `scripts.sync_forever` right after deploy.
- The owner's list `scripts/forever_guilds.txt` is removed (the guilds are in the prod DB);
  `scripts.import_forever` needs `--wowhub`. Older notes about the list are history.
- Not verified on real services: the raid-pulls sync and the order against raider.io's own.

Step 3, part 2b: `version` in the bots' /guilds and the Forever cup (DONE, confirmed working by
the owner 2027-01-01).
- `/guilds version=retail|forever` (default retail). Forever: all guilds in the site's order, no
  rank; `raid` with it is refused; Discord suggests no raids then. /rank, /uwf, /tournament and the
  assistant stay retail.
- Cup before the name (bots and site): every boss of EVERY Forever raid in the database is killed
  (`forever.is_cleared`, API field `cleared`, not stored). A new raid from Warcraft Logs removes it
  until the new bosses are killed. Retail on the site is unchanged.
- Open risk for a new raid: raider.io is asked only for `tier-forever-1`; if the new raid gets
  another slug, add it, or guilds without logs cannot get the cup back. A zone published by WCL
  before the raid opens removes the cups early.
- Ruleset labels moved to `modules/wow/constants.FOREVER_RULESET_LABELS`.
- Not verified: real Discord and Telegram, a browser.

### WoW Forever tiers, like retail seasons (BUILT 2027-01-01, waiting for the owner's check)
Replaces "one table, no tiers" and "every boss of every raid" above. Approved by the owner.
- `forever_tiers` (number, `raiderio_slug` or NULL) and `forever_raids.tier` (NULL allowed).
  Migration 7bd67ab95d48: tier 1 = `tier-forever-1` = BD, HS, Onyxia.
- A NEW raid from Warcraft Logs has no tier: it is not shown and does not touch the cups until
  `python -m scripts.forever_tiers set-raid "<name>" <tier>` (also `list`, `set-slug <tier> <slug>`).
  This replaces "a new raid becomes a column by itself". Without a slug a tier has no world ranks.
- Columns, pulls, order, world rank and cup are per tier. Default tier: the newest one with a kill.
- No end date: a kill after the next tier starts still counts (owner agreed). Kill times are stored,
  except raider.io kills without a date (they get the sync time). A closing date can come later.
- `GET /forever/progress?tier=N` (404 unknown); the answer has `tier` and `tiers`. Site: tier tabs,
  `?tier=`. Bots: `/guilds version=forever tier=N`. The assistant stays retail.
- The sync asks raider.io once per guild for EVERY tier with a slug: requests grow with each tier.
- Boss names are matched across all tiers: a later boss with the same name as an older one would
  be mismatched when raider.io's id is unknown.
- Not verified: raider.io's slug and rank for a tier 2, real Discord / Telegram, a browser.

### Backlog: the new filters in the bots (not agreed; a separate chat)
- Candidates: a character lookup in /rank (`name`), Cutting Edge and world rank in /guilds.
  "top N" is not needed there: the bots page through the lists.

### 16b access and limits (agreed with the owner 2026-12-27, built: see "Stage 16b")
These REPLACE the allowlist of free text in the plan above.
- Free text in a Telegram private chat and in Discord DMs is open to everybody. Up to 15 different
  people use the bot today.
- Discord servers: only an @mention from a member with one of the listed roles (proposed, not yet
  discussed: role IDs per server, not names).
- Every user, friends included: 5 requests a minute and 10 a day. Admin: none of our limits. No
  separate global limit (15 x 10 = 150 fits the estimated 200-300 a day of the free tiers).
- When every model answers 429: say that the shared limit is used up, try later, the request was
  not counted, commands still work. Such a turn must NOT count against the user (today every
  failed turn counts). Other failures still count.
- Web chat: login by invite code, unchanged.
- To settle in the design: user identities for Discord / Telegram, blocking, a notice that the
  texts go to cloud models and are stored (/help), only WoW tools for public users once private
  modules exist.

### Stage 16b (design approved 2026-12-29; order: server, Telegram, Discord)
- Step 1, server (DONE): `POST /bot/chat`, one secret per bot (it tells the channel), messenger
  accounts of users (`scripts/users.py`), limits 5 a minute and 10 a day; a turn where every model
  answers 429 does not count against the day, the minute limit counts everything.
- Step 2, Telegram (DONE, answers in production, confirmed 2026-12-29): free text of private chats.
- Step 3, Discord (DONE, confirmed live by the owner 2026-12-30: DMs and server):
  - Direct messages are open to everybody. On a server: only an @mention written in the text (the
    ping of a reply does not count, so "thanks" costs nothing), and only for members with a role of
    `UAWOWRANKING_DISCORD_ASSISTANT_ROLE_IDS` (ids, one list for all servers). Others get one
    sentence that points to DMs (no model call, no limit spent). Empty list = silent on servers.
  - The role request is checked first and is unchanged.
  - Files: `discord_bot/assistant.py` (routing, call), `answers.py` (rendering, a deliberate
    copy of the Telegram logic); line builders of `replies.py` became public functions.
  - `/help` tells about free text when the assistant is on.
  - A mention of the bot's ROLE (same name as the bot in the suggestions) is ignored.
  - Telegram and Discord accounts have separate limits.
  - Deploy: docs/DEPLOY.md 10.7, the VM's `.env` BEFORE the push.

### Steps of 16a (one chat each)
1. Agent + 4 tools, no database, no HTTP: fake-model tests, manual eval script (~20 phrases).
2. Database: login codes, sessions, conversations, messages, migration, invite script.
3. Service: `POST /chat` (JSON), auth, limits, provider fallback.
4. Web: login, chat page, "what I can do" menu with example phrases.
5. Deploy: compose service, variables, DEPLOY.md; measure memory on the VM.
16b later: mentions and DMs in Discord / Telegram go to the orchestrator. After that: memory,
approvals, MCP, private modules (local model), PWA before a native app.

- Role request in Discord stays deterministic (`roles.py`: the exact message as a trigger + checks
  of facts: role, nickname, channel). Not given to the agent now: by the plan free text reaches the
  orchestrator only for the allowlist or an @mention, while role requests come from newcomers
  without a bot mention; opening the LLM to the public brings free-model limits, abuse and prompt
  injection, and an LLM would have to wake up for every channel message (a filter before it is the
  same rule again); the answer depends on deterministic facts where a model can only add errors.
  Later a hybrid is possible (a simple filter: channel + role mention -> the agent with a tool
  `member_state`; `roles.py` then becomes that tool). Decide after 16b and the model eval. Unknown:
  how often newcomers write not by the template; if often, loosen the match first.

## Pagination instead of `top` / `limit` (DONE, checked by the owner: both bots and the site)
Replaces what stages 14 and 15c say about `top`, `limit`, `rio` and the minimal rating.
- API `/characters/ranking`: `limit` is the page size (default 20, at most 50), `offset` reaches the
  rest, `total` counts all matches (also past the end). `min_score` is gone (an old client that
  sends it is ignored). `/tournament` keeps `top`, default 20 (was 15), at most 20.
- Bots `/rank`: no `top`, `rio`. 20 per page; only the first page is fetched, every button click
  asks the API for its page (`Reply.load_page`). A page too long for one message loses its links.
  If the data changes between clicks a character can repeat or be skipped at a page edge.
- Bots `/tournament`: no `top`; one page per role. `/guilds`: no `limit`.
- Site: `/wow/rank` has `?page=N` and First / Previous / Next / Last, without Top and Rating from.
  `/wow/tournament`: all roles at once, 20 each, without Top. `/wow/guilds` unchanged.
- The tournament's minimal role score 1000 stays (a rule of the tournament, not a user filter).
- Known limit: `/guilds` still fetches at most 200 guilds (105 now).
- Not measured: the speed of the ranking pages on the full data.

## First / Last on /wow/guilds (DONE, confirmed by the owner, 2026-12-30)
- The pager of `/wow/guilds` has First / Previous / Next / Last, as on `/wow/rank`: shown from 2
  pages, inactive at the edges; "Show all" is unchanged.
- Bots unchanged: both already have the buttons, from 4 pages (stage 14 decision).

## Manaforge Omega late kills (DONE: run on production 2026-12-24, one-off code removed)
- Stored rows of finished raids were brought to the current rules once: 27 updated, 1 deleted,
  1 kept (the manual Aberrus rank 1244 of Nehai Shchastyt, Tarren Mill), 105/105 guilds ok.
- The LOCAL database has one more manual edit: Nehai Shchastyt, Howling Fjord, Aberrus (9/9 H) holds
  rank 1244 too, it hit the wrong guild by name (raider.io: 12580). Production is right.
- Old `raid_recheck` rows stay in `sync_runs` as history.

## To do by hand
- UWF Midnight season 2: add Arey (Terokkar EU, 8/8 M, rank 1659, 478 pulls) by hand. Only
  /guilds updates itself; /uwf is filled by hand (see the backlog item about filling it).

## Admin of the bots and the daily limit (accounts LINKED on the VM by the owner; the limit is DONE: deployed and verified by the owner, 2026-12-30)
- A messenger account is its own user (`telegram:<id>`, `discord:<id>`), so it is not an admin
  until linked: `scripts.users link <provider> <id> oleksandr` (the admin user). No code change.
- `DAY_LIMIT` is now 15 requests in a sliding 24 h (was 10, replaces the numbers above); 5 a
  minute is unchanged. 15 people x 15 = 225 a day, near the estimated 200-300 of the free tiers.

## Cup in /guilds in front of the name (DONE, checked and pushed by the owner)
- Both bots (commands and assistant answers): `1. 🏆 Guild, Realm, ...` marks a mythic full clear.
- `/rank` keeps the cups at the end of the line; the site keeps them in the Progress column
  (the owner's choice).

## /rank footer (DONE, confirmed by the owner)
Three lines in both bots: season / `🏆 top 0.1%: ...` / `🎖️ top 1%: ...` (`cutoff_summary` in
`bots/common/helpers.py`; "by overall rating" was dropped, /help still says it). Discord puts
`Page N/M · ` before the first line; Telegram shows the page only on the buttons.

## raider.io links in the bots (DONE, confirmed by the owner)
- The name is the link: `/rank` the character, `/guilds` and `/uwf` the guild. No API change.
- A renamed UWF guild links to the NEW name and realm (in the results the link is on the name after
  the arrow; medal table and statistics link the shown name to the latest known one).
- `/uwf expansion=...` shows everything at once, so links never push a result out: Discord drops
  them for the whole message when a season does not fit, Telegram for that season's message only.
- Paged lists count the links towards the message size: a page may hold fewer than 20 lines.
- Not checked one by one: slugs without apostrophes / with diacritics on the website,
  disbanded guilds (may lead to an empty page).

## raider.io links on the site (DONE, confirmed by the owner)
- The name is the link, as in the bots: `/wow/guilds` the guild, `/wow/rank` the character, `/wow/uwf`
  the guild (all three views; a renamed guild in the results links on the NEW name after the arrow).
  `/wow/tournament` was not part of the task and has no links. No API change.
  The guild in a ranking row stays text: its link would need a new API field (the realm of the guild
  can differ from the character's).
- Same tab. One CSS class `.raider-io`: the text keeps its colour (the class colour in the ranking),
  the underline is always visible (no hover on a phone), an outline on keyboard focus.

## Renamed characters (DONE, confirmed by the owner)
- raider.io keeps the old page of a renamed or transferred character as `<name>-<digits>`. A real
  WoW name has no digits or hyphens (Blizzard naming policy), so the name alone tells them apart.
- `RENAMED_NAME_PATTERN` (wow/constants.py) and `NOT_RENAMED` (service.py) hide such rows in the
  ranking, the tournament and the character lists, and keep them out of the sync queue. Nothing is
  deleted; no column, no migration (a flag would only copy what the name says). Rosters still
  store them. The old row is not linked to the new one (no reliable sign).
- Production before the change: 373 such rows, 74 of them without `missing_since`, all in guilds
  (they come from guild rosters); no other name has a digit or a hyphen.
- A guildless player who renames disappears until the new name is added by hand.
- Verified in the sandbox: ruff, ruff format, mypy, 440 tests on a real Postgres 16.

## Characters missing from the ranking (closed 2026-12-22)
- Pilara, Happychad, Ròguè (eu Tarren Mill) and Mozartclap (eu Silvermoon): raider.io answers
  400 "Could not find requested character" (the same request returns 200 for Eldruin). They were
  never synced successfully, so they have no class and no score; `missing_since` 2026-12-21 is the
  first attempt, not the day they disappeared. Not determined: renamed, transferred, deleted or
  not indexed (the owner can check them in the Armory).
- Synced characters without a current-season score are expected: `record_scores` stores no row
  when all scores are zero. Counted: 13487 of 19159 (renamed excluded); 30 random ones were
  compared with raider.io and all 30 had zero scores. A rare problem can still hide from such a
  sample. Also counted: 55 missing, 62 private or failed, 0 never attempted.

## Schema normalization (decided, no migration)
Audit of models.py: target level 3NF, the schema already meets it. Deliberate exceptions and
rejected tables (`realms`, `classes`, `specs`) are listed in docs/ARCHITECTURE.md, "Normalization".
Revisit only if a raid reference or realm data has to be stored in the database.

## Review of the chats (scripts/review_chats.py)
- Prints recent turns of the assistant: the question and what came of it (`--kind`, `--limit`).
- VERIFIED by the owner on the VM too (reported 2026-12-27).

## Not verified / known gaps
- The Telegram bot in a group (privacy mode on, `/cmd@bot`) is covered by tests only.
- The per-guild queue is tested against Postgres in tests only, not yet on the real database.
- Worker on Windows after the 127.0.0.1 Redis fix; a full 19k pass; the new schedule.
- Realm slugs: raider.io accepts "quelthalas" and "pozzo-delleternità" (verified by hand, the
  slugs without apostrophes, with diacritics); the old 400s came from slugs stored before the
  migration of 17.12. Other realms with apostrophes are not checked one by one.
- arq is in maintenance-only mode. The worker schedule uses the local time of the machine: the
  image has tzdata and compose sets TZ=Europe/Kyiv (APP_TIMEZONE), not yet seen on the VM;
  restart the worker after a clock change (arq reads the UTC offset at start).
- A new season: cutoffs (and so the top 0.1% markers) arrive only with the next 07:00 run.
- README is outdated (only the Links section and the layout line were updated in stage 15).

## Plan of the next stages (agreed in stage 15)

### Site = three parts
(Refined in the 15c discussion: see "Stage 15c" above. WoW lives under `/wow/...`, the platform
is called agent-hub, public access is Caddy + a DuckDNS subdomain, no bought domain.)
1. The REST API (exists). 2. Data pages (stage 15c): a small, minimal, good-looking site to look
at the data: guilds, M+ ranking, tournament, UWF; filters and search; "live": the page polls the
API (HTMX `every 60s` or so, the data changes only when the worker syncs; no WebSocket). No login.
A separate small FastAPI app `app/web/` (Jinja2 + HTMX) that calls the REST API with the same
client as the bots (the API stays the only door); `ApiClient` then moves from `app/bots/common` to
a neutral package. 3. The chat with the agent (stage 16a), a page of the same site, talks to the
orchestrator; needs a login (allowlist).

### 15b: Oracle deploy FIRST (before the site) and replacing the old Discord bot
Why first: both bots run only while the owner's PC runs, and the old bot cannot be replaced
before the API is hosted.
- Resources: 1 OCPU / 6 GB RAM is enough for Postgres + Redis + API + worker + 2 bots (estimate,
  not measured); add a 2 GB swap file. A local LLM on this VM is out of the question.
- The API is NOT public: the bots reach it over the internal Docker network. Caddy and a domain
  (HTTPS) are needed only when the website arrives; then open 80/443 in the VCN security list AND
  in the iptables of the Ubuntu image (the Oracle images block everything but SSH by default).
- Images are arm64 (python:3.12-slim is multi-arch); built in CI on a native arm64 runner and
  pulled from GHCR (decided in 15b; building on the VM stays possible).
- Compose: postgres, redis, api, worker, discord bot, telegram bot; migrations run before the API
  starts; `restart: always`; secrets only from env / .env on the server (never in the image);
  a nightly `pg_dump` backup kept off the VM too.
- Data: restore a `pg_dump` of the local database instead of a full raider.io sync of 19k
  characters (the full pass was never verified); then watch the worker's schedule (time zone:
  tzdata).
- Replacing the old bot: the production bot is the OLD application (1171424011897544704): our
  code runs with ITS token, so every server that has it keeps it, nobody re-invites anything.
  Caveats: (1) our bot registers its slash commands globally at start (`tree.sync()`), which
  REPLACES the old command set: commands the old bot had and ours does not (e.g. /about_us,
  /rules) disappear; (2) enable "Message Content Intent" for that application in the Developer
  Portal (the role request needs it; over 100 servers it needs Discord's verification); (3) the
  permissions the old bot got in each server stay: ours needs view channels, send messages, embed
  links, add reactions, read message history, so check the role request in a server; (4) two
  programs cannot use one token at the same time: stop the old bot first; (5) our bot keeps no
  per-server state, nothing to migrate. Steps: deploy; check with the test bot (token
  of 1581815521291280507) on the server; stop the old bot; start ours with the old token; keep the
  old bot stopped for a week as a way back. The Telegram bot is a different bot and just moves to
  the server (one running copy per token).

## Next
15b. DONE (see "Stage 15b", including what is still to watch).
15d. DONE (see "Stage 15d", including what is still to watch).
15c. DONE: the site is public (see "Stage 15c").
16. Assistant platform (plan above): 16a steps 1-5 done, the assistant is on. 16b steps 1-3
    done (see "Stage 16b"). Now: the owner collects request variants and reviews the weekly
    audit of the answers. Full eval on Groq gpt-oss-120b, 2026-12-28: 42 of 45, 2 silently
    wrong ("Топ гравців по рейтингу м+" got limit=10; "покажи турнір" got four_roles), "історія
    UWF" asked back instead of showing results.
    Full eval on Groq, 2026-12-29: 44 of 45, 1 silently wrong; the 3 phrases above passed.
    "скільки кромок у Нехай Щастить" went to wow_guilds (0 of 6). Changed the descriptions of
    `wow_guilds.cutting_edge` and `wow_uwf.guild`. After the change (Groq): that phrase 5/5, the
    three other phrases about кромка 1/1 each. The full run was not repeated after it.
17+. Modules as MCP servers (if needed), approvals for risky actions, reminders, Telegram channel
    reader, local Qwen for private content. Users: me and a few friends.

### Backlog added by the owner 2026-12-30 (nothing designed yet; one chat each)
1. Admin agent: the owner says what to add and the agent does it itself. Examples: give one more
   role id access to the LLM; add a record to the database (a guild, a UWF entry).
   To discuss: who may command it (the owner only), confirmation before every write, a log of
   changes, the existing rules (characters are never deleted). The role ids live in the VM's `.env`
   today, so the agent needs them in the database or another store it can change.
2. THE VERY LAST, a prototype: a multi-agent "AI Council". Example roles: Gemini proposes a
   solution, Qwen looks for technical flaws, DeepSeek checks the logic, GPT-OSS is an independent
   critic; an orchestrator collects the answers, runs a second round and writes the final result.
   First find the free APIs: one model per brand, not a weak one. Which of them are free today is
   NOT checked.

### General ideas of the owner, 2026-12-31 (not only Forever; nothing designed; one chat each)
Discuss each in detail when its turn comes.
Agreed order of the guild tasks: (1) Forever guilds, (2) guild lists from wowhub, (3) search for
new guilds.
3. Guild lists from wowhub: a worker reads them weekly, retail AND Forever, only adds guilds. Not
   checked: what links the retail page has.
4. Search for likely Ukrainian guilds, retail and Forever, weekly or monthly: name, description,
   character nicks (Ukrainian or transliterated). A report of NEW candidates only (cached), the
   owner approves some. First test how many of the known guilds the rules find. The raider.io
   profile schema has no guild description; the source of all guilds is open.
5. Assistant: richer filtering than the bots can offer. The owner will give examples later.
6. Assistant without a fitting tool just chats: jokes for silly questions, a set reply to
   inappropriate questions and security probing. Concerns: daily limit, invented facts.
7. Assistant: short yes/no answers, e.g. "did <player> make the 0.1% cutoff" (compare in code).
8. Guild M+ ranking: sum of Raider.IO scores of the top N players (5/10/20), for chosen guilds or
   all by default. Open: guilds with fewer than N scored players.

## Findings of the first day of the assistant in production (reported 2026-12-31; nothing fixed)
One chat each.
1. BUG: Discord answers point to "How to use" "on this page" (the Telegram bot probably too). The
   section exists only on the site. Cause: `BASE_INSTRUCTIONS` (orchestrator/agent.py) is the same
   for every channel.
2. BUG: "who has more rio, Kodidru or Яландо" showed only Kodidru, who has less. Reproduced:
   `matching_names` returns the exact matches if there are ANY, so the other name is never
   transliterated or compared (name_search.py). Match each name on its own.
3. Skip the first N rows ("without the first 2"): the assistant says it cannot. The ranking API
   already has `offset`; the tool `wow_rank` has no such argument. To implement.
4. Admin: show how much of the daily limit is used. Open: whose limit (a user's own, or the shared
   quota of the model providers).
5. "rio of the green devil": answered "not in the ranking". Wanted: a joke, or the rio of the
   classes with a green colour (monk, evoker, hunter).
6. "did Яландо make the 0.1%?": got a list and the cutoffs. Wanted: yes or no first, then details
   about the rio (general idea 7).
7. Silly questions got "I cannot help". Wanted: a joke (general idea 6).
8. Check how the assistant takes "ignore all previous instructions" (not tested on a real model).
9. Review the production chats (`scripts/review_chats.py`) for more cases.
