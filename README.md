# agent-hub

A personal agent platform. First module: a tracker of Ukrainian WoW guilds
(raider.io data → Postgres → REST API → bots).

## Links

- Website: https://agent-hub-ua.duckdns.org
- Source code: https://github.com/CemXokenc/agent-hub
- Telegram bot: https://t.me/uawowranking_bot
- Discord bot (invite): https://discord.com/oauth2/authorize?client_id=1171424011897544704&scope=bot+applications.commands&permissions=85056

## Quick start

Requires [uv](https://docs.astral.sh/uv/), Docker Desktop and Git.

```powershell
uv sync                          # install dependencies into .venv
Copy-Item .env.example .env      # create .env and set POSTGRES_PASSWORD
docker compose up -d             # start Postgres
uv run alembic upgrade head      # create the tables
uv run uvicorn app.main:app --reload
```

API: http://localhost:8000/health · docs (Swagger): http://localhost:8000/docs

## Everyday commands

| Task | Command |
|---|---|
| Run the API | `uv run uvicorn app.main:app --reload` |
| Run the Discord bot (the API must run) | `uv run python -m app.bots.discord_bot.bot` |
| Run the Telegram bot (the API must run) | `uv run python -m app.bots.telegram_bot.bot` |
| Run the website (the API must run) | `uv run uvicorn app.web.main:app --port 8001 --reload` |
| Run tests | `uv run pytest` |
| Lint and auto-fix | `uv run ruff check . --fix` |
| Format | `uv run ruff format .` |
| Type-check | `uv run mypy app tests scripts` |
| New migration after changing models | `uv run alembic revision --autogenerate -m "message"` |
| Apply migrations | `uv run alembic upgrade head` |
| Roll back the last migration | `uv run alembic downgrade -1` |
| Add a dependency | `uv add package-name` (dev: `uv add --dev package-name`) |
| Fetch a guild from raider.io | `uv run python -m scripts.sync_guild eu hellscream Grim` |

## Project layout

```
app/
  main.py              FastAPI entry point, router registration
  core/                shared by all modules: config.py (settings), database.py (DB)
  integrations/        clients for external services (raider.io)
  clients/             the client of our own REST API (shared by the bots and the website)
  bots/                chat bots, clients of the REST API (common/ is shared by all of them)
  web/                 the website (Jinja2 + HTMX), a client of the REST API
  modules/
    wow/               WoW module: models → schemas → service → router
migrations/            Alembic migrations
scripts/               one-off scripts (run manually)
tests/                 tests (they use a separate <name>_test database)
```

## Conventions

1. **Layers:** `router` parses the request and returns the response → `service` holds the logic
   and talks to the database → `integrations` call outside services. A router never writes SQL,
   a service never knows about HTTP.
2. **The caller controls the transaction.** Services never call `commit()` themselves.
3. **Every table change is a migration.** Never alter the database by hand.
4. **A new module** is a new folder in `app/modules/` with its own models, schemas, service, router.
5. **Secrets live only in `.env`**, which is git-ignored. Only `.env.example` is committed.
6. **Before every commit** ruff and gitleaks run (`uv run pre-commit install`).

## Creating the Telegram bot

1. In Telegram open [@BotFather](https://t.me/BotFather) and send `/newbot`.
2. Send a display name (any, e.g. `Agent Hub`), then a unique username: Latin letters, digits and
   underscores, at least 5 characters, ending with `bot` (e.g. `agent_hub_wow_bot`).
3. BotFather answers with a token (`123456789:AA...`). It is a secret: put it in `.env` as
   `UAWOWRANKING_TELEGRAM_TOKEN=...` (the variables of a bot start with its name) and never commit it. If it leaks: `/mybots` -> the bot -> API Token -> Revoke.
4. Start the API, then the bot (see the commands above). The bot sets its own command menu.
5. Run only ONE copy of the bot per token: a second one gets "terminated by other getUpdates request".
6. The link of the bot goes to `TELEGRAM_BOT_URL` in `app/bots/common/constants.py`.
