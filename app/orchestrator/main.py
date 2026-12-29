"""The assistant service. Run with: uv run uvicorn app.orchestrator.main:app --port 8002

It is internal: only the website and the bots call it, Caddy does not publish it.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.clients.api import ApiClient
from app.clients.config import BaseClientSettings
from app.clients.constants import API_TIMEOUT_SECONDS
from app.core.database import engine
from app.orchestrator.agent import build_agent
from app.orchestrator.config import OrchestratorSettings
from app.orchestrator.llm import build_model_chain
from app.orchestrator.router import router


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    # Settings are read here, not at import: a missing key stops the start with a clear error.
    settings = OrchestratorSettings()
    agent = build_agent(build_model_chain(settings))
    async with httpx.AsyncClient(
        base_url=BaseClientSettings().api_url, timeout=API_TIMEOUT_SECONDS
    ) as client:
        application.state.agent = agent
        application.state.bot_secrets = settings.bot_secrets()
        application.state.api = ApiClient(client)
        yield
    await engine.dispose()


app = FastAPI(title="agent-hub orchestrator", lifespan=lifespan)
app.include_router(router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
