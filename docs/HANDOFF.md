# Handoff (stage 14 in progress)

## Goal
1. UA WoW community platform: guilds and characters from raider.io (M+ scores, raid progress, UWF
   history, tournaments). One REST API; Discord bot, Telegram bot and website are thin clients.
2. Later a personal agent platform on the same base: orchestrator + modules as MCP servers.

## Environment
Windows + PowerShell, PyCharm, uv, Docker Desktop (Postgres 16, Redis 7), Python 3.12, GitHub
CemXokenc/agent-hub with CI. Deploy later: Oracle Cloud free ARM VM, Ubuntu 24.04.
Old Discord bot files are a spec only.

## Done (stages 1-13)
- Guilds, characters, tracking, sync_runs, rate-limited raider.io client (190 req / 120 s), importers.
- Per-character sync with M+ score history (seasons, character_scores, character_score_history).
  Queue by sync_attempted_at; missing characters get missing_since.
- Guild link: the roster sets guild_id only until the character's own profile has verified it.
- Auth: hashed API keys (header X-API-Key), scripts.api_keys.
- API: GET /health /guilds /characters /sync-runs /uwf; POST /guilds /characters /uwf/kills;
  DELETE /uwf/kills/{id}.
- UWF history (uwf_seasons, uwf_kills), scripts.import_uwf. Results are added by hand.
- Worker (ARQ): guilds 05:30, all characters 00/06/12/18 (5 h timeout), machine local time.
  One worker only; do not run the sync scripts at the same time.

## Stage 14: Discord bot (in progress)
- app/bots/discord_bot: thin API client (config, api, replies, bot). No database access; its own
  settings (DISCORD_TOKEN, optional DISCORD_GUILD_ID, API_URL). discord.py 2.7.
- Done: /guilds, /uwf, /help. User texts are Ukrainian, code is English.
- Run: API first, then `uv run python -m app.bots.discord_bot.bot`.
- Left: /rank (needs a scores endpoint), /tournament, /about_us, /rules. Their behaviour and texts
  come from the old bot, which is not in this repo.

## Not verified / known gaps
- The bot has never connected to a real Discord server.
- Worker on Windows after the 127.0.0.1 Redis fix; a full 19k pass.
- Realm slugs of names with apostrophes may differ between sources ("quelthalas"/"quel'thalas").
- arq is in maintenance-only mode. Schedule needs a real time zone (tzdata) before deploy.
- README is outdated.

## Next
14. Finish the Discord bot (see above). Scores are not exposed by the API yet.
    Then Telegram bot, website (Jinja2 + HTMX), Oracle deploy (Dockerfile, compose, Caddy).
15+. Assistant: orchestrator (Pydantic AI), modules as MCP servers, approvals for risky actions,
    reminders, Telegram channel reader, free cloud LLMs with fallback (never private data), local
    Qwen for private content. Users: me and a few friends.
Open: raid progress has no stage yet; is /tournament a stored event or a top-N query?
