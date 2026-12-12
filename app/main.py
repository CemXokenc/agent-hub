"""FastAPI entry point. Run with: uv run uvicorn app.main:app --reload"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.database import engine
from app.modules.wow.router import router as wow_router


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Code before `yield` runs at startup, code after it runs at shutdown.
    yield
    await engine.dispose()  # close database connections cleanly


app = FastAPI(title="agent-hub", lifespan=lifespan)

# Each module registers its own router. A new module means one new line here.
app.include_router(wow_router)


@app.get("/health", tags=["system"])
async def health() -> dict[str, str]:
    """Liveness check. Used by Docker, CI and monitoring."""
    return {"status": "ok"}
