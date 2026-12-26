"""The website: a small FastAPI app that renders HTML. It is a client of the REST API."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.clients.api import ApiClient, ApiError
from app.clients.constants import API_TIMEOUT_SECONDS
from app.clients.orchestrator import OrchestratorClient
from app.web import chat, wow
from app.web.cache import CachedApi
from app.web.config import WebSettings
from app.web.constants import (
    CACHE_MAX_ENTRIES,
    CACHE_TTL_SECONDS,
    ORCHESTRATOR_TIMEOUT_SECONDS,
    SECURITY_HEADERS,
    STATIC_DIR,
    WOW_NOT_REACHABLE,
)
from app.web.templating import render


def create_app(
    *,
    settings: WebSettings | None = None,
    api: CachedApi | None = None,
    orchestrator: OrchestratorClient | None = None,
) -> FastAPI:
    """Build the site. Tests pass `api` and `orchestrator` (built on fake transports); otherwise
    the real clients are created when the app starts and closed when it stops."""
    settings = settings or WebSettings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            if api is None:
                http = await stack.enter_async_context(
                    httpx.AsyncClient(base_url=settings.api_url, timeout=API_TIMEOUT_SECONDS)
                )
                app.state.api = CachedApi(
                    ApiClient(http), ttl_seconds=CACHE_TTL_SECONDS, max_entries=CACHE_MAX_ENTRIES
                )
            if orchestrator is None and settings.orchestrator_url:
                assistant = await stack.enter_async_context(
                    httpx.AsyncClient(
                        base_url=settings.orchestrator_url, timeout=ORCHESTRATOR_TIMEOUT_SECONDS
                    )
                )
                app.state.orchestrator = OrchestratorClient(assistant)
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.orchestrator = orchestrator
    if api is not None:
        app.state.api = api

    @app.middleware("http")
    async def add_security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    @app.exception_handler(ApiError)
    async def api_error(request: Request, error: ApiError) -> Response:
        return render(
            request,
            "error.html",
            {"title": "Data is not available", "message": WOW_NOT_REACHABLE},
            502,
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, error: StarletteHTTPException) -> Response:
        if error.status_code == 404:
            message = "There is no such page."
            if error.detail and error.detail != "Not Found":
                message = str(error.detail)
            return render(request, "error.html", {"title": "Not found", "message": message}, 404)
        return render(
            request,
            "error.html",
            {"title": "Error", "message": "Something went wrong."},
            error.status_code,
        )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/")
    async def home(request: Request) -> Response:
        return chat.home_page(request)

    app.include_router(chat.router)
    app.include_router(wow.router)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


app = create_app()
