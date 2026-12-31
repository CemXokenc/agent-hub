"""FastAPI entry point. Run with: uv run uvicorn app.main:app --reload"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.database import engine
from app.core.public_api import RateLimiter, add_public_access_rules
from app.integrations.raider_io import make_client
from app.modules.wow.router import (
    characters_router,
    forever_router,
    guilds_router,
    raids_router,
    sync_runs_router,
    tournament_router,
    uwf_router,
)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    # Code before `yield` runs at startup, code after it runs at shutdown.
    async with make_client() as client:
        application.state.raider_io = client
        yield
    await engine.dispose()  # close database connections cleanly


app = FastAPI(
    title="agent-hub",
    description="The public address (/api) is read-only and rate limited per client.",
    lifespan=lifespan,
)
add_public_access_rules(app, RateLimiter())

# Each module registers its own routers. A new router means one new line here.
app.include_router(guilds_router)
app.include_router(characters_router)
app.include_router(sync_runs_router, include_in_schema=False)  # diagnostics, not public
app.include_router(uwf_router)
app.include_router(tournament_router)
app.include_router(raids_router)
app.include_router(forever_router)


@app.get("/health", tags=["system"])
async def health() -> dict[str, str]:
    """Liveness check. Used by Docker, CI and monitoring."""
    return {"status": "ok"}
