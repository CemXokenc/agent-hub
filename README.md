# agent-hub

A personal agent platform. First module: a tracker of Ukrainian WoW guilds
(raider.io data → Postgres → REST API → bots).

## Links

- Source code: https://github.com/CemXokenc/agent-hub
<!-- TODO: add the Telegram bot link (https://t.me/<username>) and the Discord bot invite link
     (OAuth2 URL, scopes: bot + applications.commands) here, and in app/bots/common/constants.py,
     when the bots are created. -->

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
  bots/                chat bots, clients of the REST API (common/ is shared by all of them)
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
