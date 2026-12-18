# Handoff (stage 14 finished)

## Goal
1. UA WoW community platform: guilds and characters from raider.io (M+ scores, raid progress, UWF
   history, tournaments). One REST API; Discord bot, Telegram bot and website are thin clients.
2. Later a personal agent platform on the same base: orchestrator + modules as MCP servers.

## Environment
Windows + PowerShell, PyCharm, uv, Docker Desktop (Postgres 16, Redis 7), Python 3.12, GitHub
CemXokenc/agent-hub with CI. Deploy later: Oracle Cloud free ARM VM, Ubuntu 24.04.
Old Discord bot files are a spec only.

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
- app/bots/discord_bot: thin API client (config, api, replies, roles, pagination, bot). No database
  access; own settings (DISCORD_TOKEN, optional DISCORD_GUILD_ID, API_URL). discord.py 2.7.
- Done: /guilds (raid progression ranking), /rank, /tournament, /uwf (results, champions,
  stats), /about_us, /rules, /help, the role request auto-reply. Long answers are one message with page
  buttons; "first" / "last" page buttons appear from 4 pages. /uwf with an expansion shows all
  its seasons in one message, season 1 on top (no pagination). All slash commands were tried
  on a server by the owner and work as agreed.
- All bot texts are English (the role request trigger stays Ukrainian).
- The bot needs the privileged "Message Content Intent" enabled in the Developer Portal.
- Run: API first, then `uv run python -m app.bots.discord_bot.bot`.
- The old bot's output is the reference, its implementation is not: everything below is built
  from scratch, by best practice.

### Agreed decisions (all points were discussed and approved by the owner)
1. **Constants.** Two levels. `Settings` (env) only for what differs between environments or is
   tuned at deploy (tokens, URLs, request budget). `constants.py` in each package for code-level
   numbers (page size, min score, timeouts, limits): typed, named, commented. Every process (bot,
   each future agent, the orchestrator) has its own `config.py` + `constants.py`. No magic numbers
   in new code; the existing ones were moved in a separate `refactor` commit (step 5, done).
   Where they live: `app/bots/discord_bot/constants.py`, `app/integrations/constants.py`,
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
5. **/rank.** `GET /characters/ranking` (season, guilds, class, spec, role, min score, limit); the
   bot only passes parameters. Spec is chosen by name (autocomplete); the (class, spec) -> raider.io
   spec index map lives in code. The top 0.1% marker is the trophy emoji at the END of the line (so
   the layout is not broken): the character's OVERALL score >= the cutoff, whatever column is
   shown. The footer has a legend. Cutoffs: table `season_cutoffs` (season_id FK to
   `seasons`, region, score_p999, updated_at; PK season_id + region), refreshed daily at 07:00 by
   the worker (`sync_season_cutoffs`; a failed region keeps its old value). "Current season" =
   the newest row of `seasons` of the game version (confirmed in use by the owner). Known
   limit: when a new season appears, /rank shows no top 0.1% markers until the next 07:00 run.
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

## Schema normalization (decided, no migration)
Audit of models.py: target level 3NF, the schema already meets it. Deliberate exceptions and
rejected tables (`realms`, `classes`, `specs`) are listed in docs/ARCHITECTURE.md, "Normalization".
Revisit only if a raid reference or realm data has to be stored in the database.

## Not verified / known gaps
- The per-guild queue is tested against Postgres in tests only, not yet on the real database.
- Worker on Windows after the 127.0.0.1 Redis fix; a full 19k pass; the new schedule.
- Realm slugs: raider.io accepts "quelthalas" and "pozzo-delleternità" (verified by hand, the
  slugs without apostrophes, with diacritics); the old 400s came from slugs stored before the
  migration of 17.12. Other realms with apostrophes are not checked one by one.
- arq is in maintenance-only mode. Schedule needs a real time zone (tzdata) before deploy; the
  raid window 20:00-02:40 must be in the owner's time zone.
- A new season: cutoffs (and so the top 0.1% markers) arrive only with the next 07:00 run.
- README is outdated.

## Next
15. Telegram bot, website (Jinja2 + HTMX), Oracle deploy (Dockerfile, compose, Caddy).
16+. Assistant: orchestrator (Pydantic AI), modules as MCP servers, approvals for risky actions,
    reminders, Telegram channel reader, free cloud LLMs with fallback (never private data), local
    Qwen for private content. Users: me and a few friends.
