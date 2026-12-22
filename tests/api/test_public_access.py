"""The rules for requests that come from the internet (through Caddy)."""

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.public_api import RateLimiter, add_public_access_rules
from app.main import app as real_app

PROXIED = {"X-Forwarded-For": "203.0.113.7"}


@pytest_asyncio.fixture
async def api() -> AsyncIterator[AsyncClient]:
    app = FastAPI()
    add_public_access_rules(app, RateLimiter(limit=3))

    @app.api_route("/things", methods=["GET", "POST"])
    async def things() -> dict[str, str]:
        return {}

    @app.get("/sync-runs")
    async def sync_runs() -> dict[str, str]:
        return {}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://api") as client:
        yield client


async def test_internal_requests_are_not_restricted(api: AsyncClient) -> None:
    for _ in range(5):
        assert (await api.get("/things")).status_code == 200
    assert (await api.post("/things")).status_code == 200
    assert (await api.get("/sync-runs")).status_code == 200


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [("GET", "/things", 200), ("POST", "/things", 405), ("GET", "/sync-runs", 404)],
)
async def test_the_internet_can_only_read_public_data(
    api: AsyncClient, method: str, path: str, expected: int
) -> None:
    assert (await api.request(method, path, headers=PROXIED)).status_code == expected


async def test_the_limit_counts_the_address_the_proxy_saw(api: AsyncClient) -> None:
    for number in range(3):
        forged = {"X-Forwarded-For": f"10.0.0.{number}, 203.0.113.7"}
        assert (await api.get("/things", headers=forged)).status_code == 200

    refused = await api.get("/things", headers=PROXIED)
    other = await api.get("/things", headers={"X-Forwarded-For": "203.0.113.8"})

    assert refused.status_code == 429
    assert int(refused.headers["retry-after"]) > 0
    assert other.status_code == 200


def test_the_window_ends_and_the_memory_is_bounded() -> None:
    now = 0.0
    limiter = RateLimiter(limit=1, window_seconds=60, max_clients=2, clock=lambda: now)

    assert limiter.retry_after("a") is None
    assert limiter.retry_after("a") == 60
    now = 60.0
    assert limiter.retry_after("a") is None

    limiter.retry_after("b")
    limiter.retry_after("c")  # "a" is dropped
    assert limiter.retry_after("a") is None


async def test_the_docs_point_to_the_public_address_only_behind_the_proxy() -> None:
    transport = ASGITransport(app=real_app)
    async with AsyncClient(transport=transport, base_url="http://api") as client:
        public = await client.get("/docs", headers=PROXIED)
        schema = await client.get("/openapi.json", headers=PROXIED)
        local = await client.get("/docs")
        local_schema = await client.get("/openapi.json")

    assert "/api/openapi.json" in public.text
    assert "/api/openapi.json" not in local.text
    assert schema.json()["servers"] == [{"url": "/api"}]
    assert "servers" not in local_schema.json()
    assert "/sync-runs" not in schema.json()["paths"]
