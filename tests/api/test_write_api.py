"""API keys and the write endpoints."""

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.dependencies import get_raider_io_client
from app.main import app
from app.modules.auth import service as auth
from app.modules.auth.constants import VISIBLE_LENGTH
from app.modules.auth.models import ApiKey, User

GUILD = {"region": "eu", "realm": "Tarren Mill", "name": "grim"}
CHARACTER = {"region": "eu", "realm": "Tarren Mill", "name": "mdsl"}


class FakeRaiderIo:
    def __init__(self) -> None:
        self.status = 200
        self.body: dict[str, Any] | None = None  # JSON of a non-200 answer
        self.requests = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        if self.status != 200:
            return httpx.Response(self.status, json=self.body)
        if request.url.path.endswith("/guilds/profile"):
            member = {"character": {"name": "Mdsl", "realm": "Tarren Mill"}}
            return httpx.Response(200, json={"name": "Grim", "members": [member]})
        return httpx.Response(200, json={"name": "Mdsl", "realm": "Tarren Mill"})


@pytest_asyncio.fixture
async def raider_io() -> AsyncIterator[FakeRaiderIo]:
    fake = FakeRaiderIo()
    async with httpx.AsyncClient(
        base_url="https://raider.io/api/v1", transport=httpx.MockTransport(fake)
    ) as fake_client:
        app.dependency_overrides[get_raider_io_client] = lambda: fake_client
        yield fake
        app.dependency_overrides.pop(get_raider_io_client, None)


@pytest_asyncio.fixture
async def headers(session: AsyncSession) -> dict[str, str]:
    key = await auth.create_api_key(session, "tester")
    await session.commit()
    return {"X-API-Key": key}


@pytest.mark.parametrize("sent", [{}, {"X-API-Key": "ah_wrong"}])
@pytest.mark.parametrize(("path", "body"), [("/guilds", GUILD), ("/characters", CHARACTER)])
async def test_writing_needs_a_valid_key(
    client: AsyncClient,
    raider_io: FakeRaiderIo,
    sent: dict[str, str],
    path: str,
    body: dict[str, Any],
) -> None:
    response = await client.post(path, json=body, headers=sent)

    assert response.status_code == 401
    assert raider_io.requests == 0


async def test_only_a_hash_of_the_key_is_stored(
    session: AsyncSession, headers: dict[str, str]
) -> None:
    stored = (await session.scalars(select(ApiKey))).one()

    assert stored.key_hash == auth.hash_key(headers["X-API-Key"])
    assert headers["X-API-Key"].startswith(stored.prefix)
    assert headers["X-API-Key"] != stored.prefix


async def test_revoked_keys_and_inactive_users_are_rejected(session: AsyncSession) -> None:
    first = await auth.create_api_key(session, "tester")
    second = await auth.create_api_key(session, "tester")

    assert await auth.revoke_api_key(session, first[:VISIBLE_LENGTH]) == 1
    assert await auth.find_active_user(session, first) is None
    assert await auth.find_active_user(session, second) is not None

    (await session.scalars(select(User))).one().is_active = False
    assert await auth.find_active_user(session, second) is None


async def test_add_guild_tracks_it(
    client: AsyncClient, raider_io: FakeRaiderIo, headers: dict[str, str]
) -> None:
    response = await client.post("/guilds", json=GUILD, headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert (body["guild"]["name"], body["guild"]["is_tracked"]) == ("Grim", True)
    assert body["characters_saved"] == 1


async def test_add_character_is_201_then_200(
    client: AsyncClient, raider_io: FakeRaiderIo, headers: dict[str, str]
) -> None:
    first = await client.post("/characters", json=CHARACTER, headers=headers)
    second = await client.post("/characters", json=CHARACTER, headers=headers)

    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["character"]["id"] == second.json()["character"]["id"]


@pytest.mark.parametrize(("upstream", "expected"), [(404, 404), (500, 502)])
async def test_raider_io_errors_are_translated(
    client: AsyncClient,
    raider_io: FakeRaiderIo,
    headers: dict[str, str],
    upstream: int,
    expected: int,
) -> None:
    raider_io.status = upstream

    response = await client.post("/characters", json=CHARACTER, headers=headers)

    assert response.status_code == expected


async def test_a_private_profile_is_a_422_not_a_403(
    client: AsyncClient, raider_io: FakeRaiderIo, headers: dict[str, str]
) -> None:
    raider_io.status = 403
    raider_io.body = {"statusCode": 403, "error": "Forbidden", "message": "Profile is private"}

    response = await client.post("/characters", json=CHARACTER, headers=headers)

    assert response.status_code == 422
    assert "private" in response.json()["detail"]


@pytest.mark.parametrize("change", [{"region": "kr"}, {"game_version": "forever"}, {"extra": 1}])
async def test_invalid_input_never_reaches_raider_io(
    client: AsyncClient,
    raider_io: FakeRaiderIo,
    headers: dict[str, str],
    change: dict[str, Any],
) -> None:
    response = await client.post("/guilds", json={**GUILD, **change}, headers=headers)

    assert response.status_code == 422
    assert raider_io.requests == 0
