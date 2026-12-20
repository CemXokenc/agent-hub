# Architecture map

Read this first to decide WHICH files to open. It is a map, not a source of truth: if it disagrees
with the code, the code wins (and this file gets fixed).

## How to work with the repo
- Read docs/HANDOFF.md (state, decisions, open issues) and this file.
- Then open only the files the task touches, plus their tests. Do not read the whole repo.
- Never read uv.lock. Keep command output short (tail, grep).

## Data flow
    raider.io -> app/integrations -> app/modules/wow/sync.py -> service.py -> Postgres
    Postgres -> service / ranking / raid_progress / uwf -> router.py -> REST API -> bots (Discord, Telegram)
The worker and the scripts call the same use cases in sync.py. A bot never touches the database.

## Where things are
| Area | Files |
|---|---|
| App entry, settings, DB session | app/main.py, app/core/ |
| raider.io client, rate limit, retries | app/integrations/ (raider_io.py, resilience.py) |
| API keys for write endpoints | app/modules/auth/ |
| Tables, DB trigger for realm slugs | app/modules/wow/models.py |
| API shapes and input validation | app/modules/wow/schemas.py |
| HTTP endpoints | app/modules/wow/router.py |
| Queries and writes (no commit) | app/modules/wow/service.py |
| Use cases: all syncing | app/modules/wow/sync.py |
| /rank and /tournament queries | app/modules/wow/ranking.py, specs.py |
| Raid progress | app/modules/wow/raid_progress.py, raids.py |
| UWF history (entered by hand) | app/modules/wow/uwf.py |
| Realm slugs and display names | app/modules/wow/utils.py, realms.py |
| Regions, game versions | app/modules/wow/regions.py, game_versions.py |
| Constants (one `constants.py` per package) | app/modules/wow/ (also column lengths), app/modules/auth/, app/integrations/, app/bots/common/, app/bots/discord_bot/ |
| Schedule, job ids | app/worker.py, app/worker_constants.py |
| Code shared by the bots | app/bots/common/: api.py (API client), config.py (base settings), constants.py (API paths, shared decisions, project links), helpers.py (age_text, parse_guilds, check_class_and_spec, project_links) |
| Discord bot | app/bots/discord_bot/: bot.py (commands), replies.py (texts), pagination.py, roles.py (role request) |
| Telegram bot | app/bots/telegram_bot/: bot.py (start, polling, command menu), handlers.py (commands, page buttons, free-text seam, error handler), args.py (`key=value` arguments), replies.py (HTML pages), pagination.py (reply store + buttons) |
| CLI tools and one-off imports | scripts/ |
| Deploy: image, prod compose, VM scripts, runbook | Dockerfile, docker-compose.prod.yml (the dev one is docker-compose.yml), deploy/ (deploy.sh, ssh-entry.sh, backup.sh, restore.sh, restore-check.sh, setup-vm.sh, env.prod.example), docs/DEPLOY.md, jobs `image` and `deploy` in .github/workflows/ci.yml |
| Migrations | migrations/ |
| Tests | tests/{api,bots,services,sync,unit}/, fixtures in tests/conftest.py |

## Decisions that are easy to break
- Layers: router (thin) -> service (no commit) -> integrations. Use cases live in sync.py.
- Identity: (game_version, region, realm_slug, lower(name)). Characters are never deleted.
- The realm slug rule exists twice: utils.py and the trigger in models.py. Change both.
- Schema changes: alembic autogenerate, then add CHECKs, triggers and renames by hand.
- No magic numbers: constants.py of the package; Settings only for per-environment values.
  Column lengths are shared by models.py and schemas.py through wow/constants.py (and auth/).
- Bots: environment variables of one bot start with its name (UAWOWRANKING_DISCORD_TOKEN, via
  env_prefix in its config.py); API_URL is shared and has no prefix.
- Bots: what both need lives in app/bots/common/; each bot keeps its own config.py (subclass of
  BaseBotSettings with its token), constants.py and rendering (replies, pagination). Rendering is
  deliberately not shared (no Formatter abstraction).
- Tests need a real Postgres (<db>_test); raider.io is faked with httpx.MockTransport.
- Production: ONE image for api, worker, migrate and the bots; the worker is ONE container; no port
  is published (the API is internal); a service gets only the variables it needs (listed in
  docker-compose.prod.yml); the image of a commit is `ghcr.io/cemxokenc/agent-hub:<sha>`.

## Normalization
Target level is 3NF (BCNF holds as well: the only determinants are `id` and the identity index).
4NF/5NF do not apply. These deviations are deliberate, do not "fix" them:
- `score_*` columns (all, dps, healer, tank, spec_0..3): a fixed set from raider.io; the ranking
  index and the "did any score change?" comparison need one wide row.
- `character_scores` duplicates the latest `character_score_history` row: it is the ranking cache.
- `uwf_kills.guild_name` / `realm_slug` have no FK to `guilds`: they are history as it was then.
- `uwf_kills.progress` ("9/9 M") is display text only, never filtered or sorted.
- `guild_raid_progress.bosses_total` depends on `raid_slug` only: the raid reference lives in
  `raids.py`, a `raids` table would add a join for nothing.
- `sync_runs.details` (JSONB) is a diagnostic log, not domain data.
Not added on purpose: a `realms` table (it would change the identity rule and the slug trigger) and
`classes` / `specs` tables (the (class, spec) map lives in `specs.py`). Note: the meaning of
`score_spec_N` depends on the character's class; that link exists only in code.
