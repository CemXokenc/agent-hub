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
                                                                        \-> website (app/web, behind Caddy)
The worker and the scripts call the same use cases in sync.py. A bot or the website never touches
the database: both talk to the REST API through app/clients/.
The website also talks to the orchestrator (login and chat), through app/clients/orchestrator.py.
The bots send free text to `/bot/chat`: Telegram private chats; Discord DMs and @mentions.

## Where things are
| Area | Files |
|---|---|
| App entry, settings, DB session | app/main.py, app/core/ |
| Rules of the public API (read-only, rate limit) | app/core/public_api.py, constants.py; deploy/Caddyfile |
| raider.io client, rate limit, retries | app/integrations/ (raider_io.py, resilience.py) |
| API keys for write endpoints; login codes and web sessions of the chat; messenger accounts of users (scripts/users.py) | app/modules/auth/ |
| Stored conversations and messages of the assistant | app/modules/assistant/ (models.py, service.py); the weekly audit file (report.py; worker job, scripts/weekly_audit.py) |
| Tables, DB trigger for realm slugs | app/modules/wow/models.py |
| API shapes and input validation | app/modules/wow/schemas.py |
| HTTP endpoints | app/modules/wow/router.py |
| Queries and writes (no commit) | app/modules/wow/service.py |
| Use cases: all syncing | app/modules/wow/sync.py |
| /rank and /tournament queries | app/modules/wow/ranking.py, rank_filters.py (class/spec/role selection), specs.py |
| Game week start (weekly reset per region) | app/modules/wow/weeks.py |
| Raid progress | app/modules/wow/raid_progress.py, raids.py; history: backfill in sync.py, scripts/backfill_raid_history.py |
| WoW Forever: tables, tiers, progress query and per-boss upsert (sync order: `sync_forever` in sync.py); guild list parsing (pure) | app/modules/wow/forever.py, forever_list.py; app/integrations/warcraftlogs.py; scripts/import_forever.py, scripts/sync_forever.py, scripts/forever_tiers.py (which tier a raid belongs to) |
| UWF history (entered by hand) | app/modules/wow/uwf.py; the guild tables built from it (placements, medal table, statistics: pure, shared by the site and both bots) app/modules/wow/uwf_views.py |
| Guild list of the /rank filter (pure: order by raid progress, one option per name) | app/modules/wow/guild_options.py |
| Filters of the guild ranking: names, Cutting Edge, world rank (pure; used by the chat) | app/modules/wow/guild_filters.py |
| Search of a character by a Cyrillic or slightly wrong name (pure) | app/modules/wow/name_search.py |
| Links to raider.io pages (pure) | app/modules/wow/raider_io_links.py |
| Realm slugs and display names | app/modules/wow/utils.py, realms.py |
| Regions, game versions | app/modules/wow/regions.py, game_versions.py |
| Constants (one `constants.py` per package) | app/modules/wow/ (also column lengths), app/modules/auth/, app/modules/assistant/, app/integrations/, app/clients/, app/bots/common/, app/bots/discord_bot/, app/web/ |
| Assistant: agent, models with fallback, tools (deploy: compose service `orchestrator`, profile `assistant`) | app/orchestrator/: agent.py (run_turn), llm.py, config.py, constants.py, modules/ (wow.py: tools; wow_data.py: request -> API); manual eval scripts/eval_agent.py + eval_cases.py |
| Assistant service: login, web and bot chat turns (`/chat`, `/bot/chat`), limits, history | app/orchestrator/: main.py, router.py, schemas.py, chat.py (use cases, commit), history.py |
| Schedule, job ids | app/worker.py, app/worker_constants.py |
| Client of our REST API (bots and website) | app/clients/: api.py (ApiClient, ApiError with status and detail), orchestrator.py (OrchestratorClient: website and Telegram bot), constants.py (paths, timeout), config.py (BaseClientSettings: API_URL) |
| Code shared by the bots | app/bots/common/: config.py (BaseBotSettings), constants.py (shared decisions, project links), helpers.py (age_text, parse_guilds, check_class_and_spec, project_links) |
| Discord bot | app/bots/discord_bot/: bot.py (commands), replies.py (texts), pagination.py, roles.py (role request), assistant.py (DMs and @mentions -> assistant), answers.py (a reply of the assistant -> pages), guild_suggestions.py (/rank guild autocomplete) |
| Telegram bot | app/bots/telegram_bot/: bot.py (start, polling, command menu), handlers.py (commands, page buttons, free text -> assistant, error handler), answers.py (a reply of the assistant -> pages), args.py (`key=value` arguments), replies.py (HTML pages), pagination.py (reply store + buttons) |
| Website | app/web/: main.py (create_app, error pages, security headers, /health), wow.py (the four pages; /wow/guilds has a retail and a Forever view, chosen by `?version=` or a cookie), chat.py (login, logout, chat turn; "How to use" is templates/_how_to_use.html), answers.py (a reply of the assistant -> a table), forms.py (query strings), uwf.py (the UWF results view), cache.py (CachedApi: TTL cache of API answers), config.py (SITE_HOST, ORCHESTRATOR_URL), constants.py, templating.py, templates/, static/ (site.css, htmx.min.js, rank.js, chat.js); table macros in templates/wow/_tables.html |
| CLI tools and one-off imports | scripts/ (find_gaps.py: read-only report of characters without fresh data; review_chats.py: recent turns of the assistant) |
| Deploy: image, prod compose, VM scripts, runbook | Dockerfile, docker-compose.prod.yml (the dev one is docker-compose.yml), deploy/ (deploy.sh, ssh-entry.sh, backup.sh, restore.sh, restore-check.sh, setup-vm.sh, env.prod.example, Caddyfile), docs/DEPLOY.md, jobs `image` and `deploy` in .github/workflows/ci.yml |
| Migrations | migrations/ |
| Tests | tests/{api,bots,clients,orchestrator,services,sync,unit,web}/, fixtures in tests/conftest.py |

## Decisions that are easy to break
- Layers: router (thin) -> service (no commit) -> integrations. Use cases live in sync.py.
- Identity: (game_version, region, realm_slug, lower(name)). Characters are never deleted.
- A name like `<name>-<digits>` is a renamed character: every list of characters and the sync queue
  must filter it with `service.NOT_RENAMED`.
- The realm slug rule exists twice: utils.py and the trigger in models.py. Change both.
- Schema changes: alembic autogenerate, then add CHECKs, triggers and renames by hand.
- No magic numbers: constants.py of the package; Settings only for per-environment values.
  Column lengths are shared by models.py and schemas.py through wow/constants.py (and auth/).
- Bots: environment variables of one bot start with its name (UAWOWRANKING_DISCORD_TOKEN, via
  env_prefix in its config.py); API_URL is shared and has no prefix.
- Bots: what both need lives in app/bots/common/; each bot keeps its own config.py (subclass of
  BaseBotSettings with its token), constants.py and rendering (replies, pagination). Rendering is
  deliberately not shared (no Formatter abstraction).
- Website: a client of the API like the bots. It never loads the database settings (app.core.config,
  app.core.database, sqlalchemy: a test checks it) and does not import app.bots; the few decisions it
  shares with the bots (the tournament guild, the links) are copies kept equal
  by tests/web/test_site_rules.py.
- Website: the server always renders the WHOLE page; htmx swaps a part (`hx-select` + `hx-target`).
  So there are no partial templates and every page works without JavaScript (static/rank.js only
  improves one form: spec and role boxes that follow the chosen classes, the guild
  autocomplete). Every query string
  is checked in forms.py before it reaches the API and the cache (the cache is bounded).
- Website chat: the site keeps the session token in a cookie and passes it on; it checks and
  stores nothing. Every POST checks `Origin`. Without `ORCHESTRATOR_URL` the login and the chat
  do not exist.
- Long lists: the API pages them (`limit`/`offset`). The bots fetch a `/rank` page on each click
  (`Reply.load_page`); the page size (`RANKING_DEFAULT_LIMIT`) must not exceed the bots' MAX_LINES.
- Orchestrator: one model call per turn (tools are output functions and only return a request, no
  retries). The agent core (agent, llm, config, history, modules) imports no database and the
  orchestrator never imports app.bots; only its service (main, router, chat) uses the database
  (auth and assistant tables). WoW data comes through ApiClient only. Tool docstrings and argument
  descriptions are a part of the prompt: keep them short.
- Tests need a real Postgres (<db>_test); raider.io is faked with httpx.MockTransport.
- Production: ONE image for api, worker, migrate, the bots and the site; the worker is ONE container;
  only `caddy` (profile `web`) publishes ports, 80 and 443 (the API is public under `/api`, read-only,
  see app/core/public_api.py: a new GET endpoint is public by default); a service gets only the variables it needs (listed in
  docker-compose.prod.yml); the image of a commit is `ghcr.io/cemxokenc/agent-hub:<sha>`.

## Normalization
Target level is 3NF (BCNF holds as well: the only determinants are `id` and the identity index).
4NF/5NF do not apply. These deviations are deliberate, do not "fix" them:
- `score_*` columns (all, dps, healer, tank, spec_0..3): a fixed set from raider.io; the ranking
  index and the "did any score change?" comparison need one wide row.
- `character_scores` duplicates the latest `character_score_history` row: it is the ranking cache.
  The history is also the baseline of the weekly gain, so there is no separate weekly table.
- `uwf_kills.guild_name` / `realm_slug` have no FK to `guilds`: they are history as it was then.
- `uwf_kills.progress` ("9/9 M") is display text only, never filtered or sorted.
- `guild_raid_progress.bosses_total` depends on `raid_slug` only: the raid reference lives in
  `raids.py`, a `raids` table would add a join for nothing.
- `forever_*` tables: Forever raids and bosses ARE data in the database (a new raid must appear as a
  column without code); counts and pull sums are computed by the query, never stored.
- `sync_runs.details` (JSONB) is a diagnostic log, not domain data.
Not added on purpose: a `realms` table (it would change the identity rule and the slug trigger) and
`classes` / `specs` tables (the (class, spec) map lives in `specs.py`). Note: the meaning of
`score_spec_N` depends on the character's class; that link exists only in code.
