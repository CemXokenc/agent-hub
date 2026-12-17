# Handoff (stage 14 almost done)

Code map: docs/ARCHITECTURE.md (read it to pick which files to open).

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

## Constants and settings
- `Settings` (env) only for what differs between environments or is tuned at deploy (tokens, URLs,
  request budget). `constants.py` in each package for code-level numbers: typed, named, commented.
  Every process (bot, each future agent, the orchestrator) has its own config + constants.
- Files: app/modules/wow/constants.py, app/bots/discord_bot/constants.py,
  app/integrations/constants.py, app/worker_constants.py. No magic numbers in new code.
- Left as they are: auth (VISIBLE_LENGTH, token size) and resilience.py (retry delays), they are
  already named constants in their own modules.

## Done (stages 1-13)
- Guilds, characters, tracking, sync_runs, rate-limited raider.io client (190 req / 120 s), importers.
- Per-character sync with M+ score history (seasons, character_scores, character_score_history).
  Queue by sync_attempted_at; missing characters get missing_since.
  `scripts.sync_characters --per-guild N` takes at most N characters of each guild (characters
  without a guild are skipped); `--limit 0` means no limit. Used to fill test data quickly.
- Guild link: the roster sets guild_id only until the character's own profile has verified it.
- Auth: hashed API keys (header X-API-Key), scripts.api_keys.
- UWF history (uwf_seasons, uwf_kills), scripts.import_uwf. Results are added by hand.

## Stage 14: Discord bot
- app/bots/discord_bot: thin API client (config, constants, api, replies, roles, pagination, bot).
  No database access; own settings (DISCORD_TOKEN, optional DISCORD_GUILD_ID, API_URL). discord.py 2.7.
- All bot texts are English (the role request trigger stays Ukrainian).
- The bot needs the privileged "Message Content Intent" enabled in the Developer Portal.
- Run: API first, then `uv run python -m app.bots.discord_bot.bot`.
- Commands: /guilds, /rank, /tournament, /uwf, /about_us, /rules, /help + the role request reply.
  tournament_custom was dropped (obsolete).
- Long answers: one message with page buttons (first/last buttons from 4 pages). /guilds shows
  everybody by default (up to 200), in pages of 20 lines.
- Answers that must be seen at once: /tournament is ONE embed (one background) with a list per
  role, cut with "... and N more" if the lists do not fit 4096 characters. /uwf with an expansion
  is one embed per season in ONE message (6000 characters). Discord has no width setting, so every
  season embed ends with an invisible line of `UWF_PAD_WIDTH` non-breaking spaces + U+200B.
- Realms: `realm_slug` drops apostrophes and keeps diacritics ("pozzo-delleternità"), in Python
  (utils.py) and in the database trigger (migration 2654f9f36ce6, irreversible for the data).
  Guild and character names are stored as raider.io writes them. API answers also carry
  `realm_name` from app/modules/wow/realms.py (hand-written dictionary, else title-cased slug);
  sync logs "add it to REALM_NAMES" for a realm it cannot spell.
- A trophy at the end of a line: /rank = overall score in the top 0.1% of the region (the footer
  shows the cutoff of every region), /guilds = the raid is cleared on mythic.

### API added in stage 14
- `GET /characters/ranking` (season, guild (repeatable), guildless, class_name, spec, role,
  min_score, limit): sorted by the spec, role or overall score; `cutoffs` = region -> the top 0.1% cutoff; `in_top_cutoff` = the OVERALL score
  is in the top 0.1% of the region (whatever is shown). Missing characters are not ranked.
- `GET /tournament` (region, realm, guild, format = three_roles | four_roles, top <= 20): best
  players of one guild per role, min role score 1000; melee/ranged by (class, spec); one
  character may be in several lists. Shares the query with /rank (app/modules/wow/ranking.py).
- `GET /raids`, `GET /raids/progress` (raid, limit): ranking of tracked guilds by progress
  (mythic > heroic > normal, bosses killed, world rank). Read from the table, never from raider.io.
- Tables: `season_cutoffs`, `guild_raid_progress` (migrations b25185821afd, 02ddad765f7e).
- Knowledge of the game: app/modules/wow/specs.py ((class, spec) -> raider.io spec_N, role,
  melee/ranged) and app/modules/wow/raids.py (tracked raids; the LAST is current, only for it
  pulls / best % are asked from live tracking).

### Worker (ARQ, one worker, max_jobs = 1, machine local time)
| Time | Job |
|---|---|
| 03:30, 09:00, 14:30 | characters, one pass each (~3.5 h, timeout 5 h) |
| 07:00 | season cutoffs (top 0.1%) |
| 07:15 | guild rosters |
| 20:00-02:40, every 20 min | raid progress (all tracked guilds, no skipped requests) |

The raid window 20:00-03:00 must stay free of long jobs. Schedule constants: app/worker_constants.py.

### Scripts for one-off runs
`scripts.sync_characters [--per-guild N] [--limit N]`, `scripts.sync_cutoffs`,
`scripts.sync_raid_progress`, `scripts.check_spec_map` (read-only: compares the spec map with the
scores in the DB). Do not run them while the worker is running.

## Not verified / known gaps
- Never called against the real raider.io: season-cutoffs, live-tracking boss-attempts and the
  guild profile fields raid_progression / raid_rankings (written from the old bot and tests with
  fake responses).
- RAIDS in raids.py (tier-mn-1, the-venomous-abyss) are the slugs from the old bot: check them
  against raider.io, and the display names.
- The spec map is unverified for: Evoker spec order, Demon Hunter Devourer (index 2 assumed),
  Survival Hunter (melee assumed). Run `scripts.check_spec_map` after the first big sync.
- "Current season" = the newest row of `seasons` (not verified on real data).
- The bot commands were tested without Discord: option renaming ("class", "format") and the spec
  autocomplete (reads the "class" option) must be tried on a server. /uwf with an expansion is
  expected to fit one message, to be confirmed on real data.
- Worker on Windows after the 127.0.0.1 Redis fix; a full 19k pass; the new schedule; the cron
  times need a real time zone (tzdata) before deploy, and the raid window must be in the owner's.
- After migration 2654f9f36ce6: check that the characters which failed with 400 now sync. The
  raider.io API accepted `quelthalas` and `pozzo-delleternità`; other realms were not tried.
  Capitalization in REALM_NAMES is checked against raider.io only for these two.
- The /uwf width is not tried in Discord (desktop and phone); a long padding line may wrap.
- About 14 characters get 403 from raider.io (reason unknown, maybe hidden profiles); they fail
  on every pass and do not break the run.
- arq is in maintenance-only mode. README is outdated.

## Next
14. Try the bot on a server, fix what shows up. Then Telegram bot, website (Jinja2 + HTMX),
    Oracle deploy (Dockerfile, compose, Caddy).
15+. Assistant: orchestrator (Pydantic AI), modules as MCP servers, approvals for risky actions,
    reminders, Telegram channel reader, free cloud LLMs with fallback (never private data), local
    Qwen for private content. Users: me and a few friends.
