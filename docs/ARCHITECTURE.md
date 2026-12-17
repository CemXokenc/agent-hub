# Architecture map

Read this first to decide WHICH files to open. It is a map, not a source of truth: if it disagrees
with the code, the code wins (and this file gets fixed).

## How to work with the repo
- Read docs/HANDOFF.md (state, decisions, open issues) and this file.
- Then open only the files the task touches, plus their tests. Do not read the whole repo.
- Never read uv.lock. Keep command output short (tail, grep).

## Data flow
    raider.io -> app/integrations -> app/modules/wow/sync.py -> service.py -> Postgres
    Postgres -> service / ranking / raid_progress / uwf -> router.py -> REST API -> Discord bot
The worker and the scripts call the same use cases in sync.py. The bot never touches the database.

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
| Regions, game versions, numbers | app/modules/wow/regions.py, game_versions.py, constants.py |
| Schedule | app/worker.py, app/worker_constants.py |
| Discord bot | app/bots/discord_bot/: bot.py (commands), api.py, replies.py (texts), pagination.py |
| CLI tools and one-off imports | scripts/ |
| Migrations | migrations/ |
| Tests | tests/{api,bots,services,sync,unit}/, fixtures in tests/conftest.py |

## Decisions that are easy to break
- Layers: router (thin) -> service (no commit) -> integrations. Use cases live in sync.py.
- Identity: (game_version, region, realm_slug, lower(name)). Characters are never deleted.
- The realm slug rule exists twice: utils.py and the trigger in models.py. Change both.
- Schema changes: alembic autogenerate, then add CHECKs, triggers and renames by hand.
- No magic numbers: constants.py of the package; Settings only for per-environment values.
- Tests need a real Postgres (<db>_test); raider.io is faked with httpx.MockTransport.
