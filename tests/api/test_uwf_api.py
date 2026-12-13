"""UWF history: hand-entered results, file import and the endpoints."""

from typing import Any

import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth import service as auth
from app.modules.wow.importers import parse_uwf
from app.modules.wow.uwf import import_kills

KILL: dict[str, Any] = {
    "expansion": "Midnight",
    "season": 2,
    "boss": "Ula'tek",
    "realm": "Tarren Mill",
    "guild_name": "Tauren Milfs",
    "world_rank": 1338,
    "pulls": 354,
}


@pytest_asyncio.fixture
async def headers(session: AsyncSession) -> dict[str, str]:
    key = await auth.create_api_key(session, "tester")
    await session.commit()
    return {"X-API-Key": key}


async def test_add_then_correct_a_result(client: AsyncClient, headers: dict[str, str]) -> None:
    first = await client.post("/uwf/kills", json=KILL, headers=headers)
    # same guild typed differently; boss and pulls left out must keep the stored values
    again = {**KILL, "guild_name": "tauren milfs", "expansion": "midnight", "world_rank": 1300}
    del again["boss"], again["pulls"]
    second = await client.post("/uwf/kills", json=again, headers=headers)

    assert (first.status_code, second.status_code) == (201, 200)
    [stored] = (await client.get("/uwf")).json()
    assert (stored["world_rank"], stored["pulls"], stored["boss"]) == (1300, 354, "Ula'tek")
    assert stored["realm_slug"] == "tarren-mill"


async def test_a_new_season_needs_a_boss(client: AsyncClient, headers: dict[str, str]) -> None:
    body = {key: value for key, value in KILL.items() if key != "boss"}

    response = await client.post("/uwf/kills", json=body, headers=headers)

    assert response.status_code == 422


async def test_writing_needs_a_key_and_delete_works(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    assert (await client.post("/uwf/kills", json=KILL)).status_code == 401
    created = await client.post("/uwf/kills", json=KILL, headers=headers)
    url = f"/uwf/kills/{created.json()['id']}"

    assert (await client.delete(url)).status_code == 401
    assert (await client.delete(url, headers=headers)).status_code == 204
    assert (await client.delete(url, headers=headers)).status_code == 404


async def test_import_keeps_corrections_and_orders_the_list(
    client: AsyncClient, session: AsyncSession
) -> None:
    text = """Dragonflight
Season 1 (Raszageth)
B, Tarren Mill, 1228 rank, 324 pulls
A, Tarren Mill, 1007 rank, 173 pulls
Midnight
Season 1 (Midnight Falls)
C, Hellscream, 9/9 M, 5 rank, 1 pulls
"""
    assert await import_kills(session, parse_uwf(text)) == 3
    assert await import_kills(session, parse_uwf(text.replace("1228", "1"))) == 0
    await session.commit()

    everything = (await client.get("/uwf")).json()
    only = (await client.get("/uwf", params={"expansion": "midnight", "season": 1})).json()

    assert [(k["guild_name"], k["world_rank"]) for k in everything] == [
        ("A", 1007),
        ("B", 1228),
        ("C", 5),
    ]
    assert [k["guild_name"] for k in only] == ["C"]
