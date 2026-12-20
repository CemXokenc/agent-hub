"""Helpers of the website tests: the site on top of a faked (or the real) REST API."""

from collections.abc import Callable
from typing import Any

import httpx
from httpx import ASGITransport, AsyncClient

from app.clients.api import ApiClient
from app.web.cache import CachedApi
from app.web.config import WebSettings
from app.web.main import create_app

Handler = Callable[[httpx.Request], httpx.Response]

RAID = {"slug": "raid", "name": "The Raid", "is_current": True}
OLD_RAID = {"slug": "old-raid", "name": "The Old Raid", "is_current": False}


def site_over(api_client: httpx.AsyncClient, *, ttl_seconds: float = 0) -> AsyncClient:
    """A client that talks to the website; the website talks to `api_client`."""
    api = CachedApi(ApiClient(api_client), ttl_seconds=ttl_seconds, max_entries=8)
    app = create_app(settings=WebSettings(_env_file=None), api=api)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://site")


def site_for(handler: Handler) -> AsyncClient:
    fake = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://api")
    return site_over(fake)


def routes(table: dict[str, Any]) -> Handler:
    """A faked API: every path of `table` answers with its body (a Response is sent as it is)."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = table[request.url.path]
        return body if isinstance(body, httpx.Response) else httpx.Response(200, json=body)

    return handler


def progress_row(**fields: Any) -> dict[str, Any]:
    row = {
        "guild_name": "Grim",
        "region": "eu",
        "realm_slug": "tarren-mill",
        "difficulty": "heroic",
        "bosses_killed": 3,
        "bosses_total": 9,
        "world_rank": 120,
        "pulls": 45,
        "best_percent": 12.5,
    }
    return {**row, **fields}


def progress(*entries: dict[str, Any], updated_at: str | None = "2026-12-17T11:48:00Z") -> Any:
    return {"raid": RAID, "total": len(entries), "updated_at": updated_at, "entries": list(entries)}


def ranked(name: str, **fields: Any) -> dict[str, Any]:
    row = {
        "name": name,
        "region": "eu",
        "realm_slug": "howling-fjord",
        "class_name": "Mage",
        "active_spec": "Frost",
        "guild_name": "Фортеця",
        "score": 3300.0,
        "score_all": 3300.0,
        "in_top_cutoff": False,
    }
    return {**row, **fields}


def kill(
    guild: str, rank: int, *, expansion: str = "Midnight", season: int = 1, **fields: Any
) -> Any:
    row = {
        "id": 1,
        "game_version": "retail",
        "expansion": expansion,
        "season": season,
        "boss": f"Boss {season}",
        "region": "eu",
        "realm_slug": "hellscream",
        "guild_name": guild,
        "world_rank": rank,
        "pulls": None,
        "progress": None,
        "renamed_to_name": None,
        "renamed_to_realm_slug": None,
    }
    return {**row, **fields}
