"""GET /tournament: the best players of a guild per role."""

from typing import Any

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.ranking_data import add_guild, add_player, add_player_with

QUERY = {"region": "eu", "realm": "Howling Fjord", "guild": "фортеця"}


async def seed(session: AsyncSession) -> None:
    fortress = await add_guild(session, "Фортеця")
    other = await add_guild(session, "Other")
    players: list[tuple[str, str, str, dict[str, float]]] = [
        ("Tank1", "Druid", "Guardian", {"score_all": 2000, "score_tank": 2000, "score_dps": 800}),
        ("Tank2", "Death Knight", "Blood", {"score_all": 1500, "score_tank": 1500}),
        ("TankLow", "Warrior", "Protection", {"score_all": 900, "score_tank": 900}),
        ("Heal1", "Priest", "Holy", {"score_all": 2200, "score_healer": 2200}),
        # One player, two roles: he may be in the tank and in the healer list.
        ("Both", "Druid", "Restoration",
         {"score_all": 1800, "score_healer": 1800, "score_tank": 1200}),
        ("MeleeDK", "Death Knight", "Frost", {"score_all": 2500, "score_dps": 2500}),
        ("Rogue", "Rogue", "Subtlety", {"score_all": 2400, "score_dps": 2400}),
        ("FrostMage", "Mage", "Frost", {"score_all": 2600, "score_dps": 2600}),
        ("Shadow", "Priest", "Shadow", {"score_all": 2300, "score_dps": 2300}),
    ]  # fmt: skip
    for name, class_name, spec, scores in players:
        await add_player_with(
            session, name, guild_id=fortress, class_name=class_name, spec=spec, scores=scores
        )
    await add_player(  # a better player of another guild is not a part of this tournament
        session, "Stranger", guild_id=other, class_name="Mage", spec="Fire",
        score_all=3500, score_dps=3500,
    )  # fmt: skip
    await session.commit()


async def tournament(client: AsyncClient, **params: Any) -> dict[str, Any]:
    response = await client.get("/tournament", params={**QUERY, **params})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def lists(body: dict[str, Any]) -> dict[str, list[str]]:
    return {c["key"]: [e["name"] for e in c["entries"]] for c in body["categories"]}


async def test_three_roles_is_the_default(client: AsyncClient, session: AsyncSession) -> None:
    await seed(session)

    body = await tournament(client)

    assert body["season"] == "season-mn-2"
    assert body["guild_name"] == "Фортеця"
    assert lists(body) == {
        "tank": ["Tank1", "Tank2", "Both"],  # TankLow is below the minimum of 1000
        "healer": ["Heal1", "Both"],
        "dps": ["FrostMage", "MeleeDK", "Rogue", "Shadow"],
    }
    assert body["categories"][0]["entries"][0]["score"] == 2000


async def test_four_roles_split_dps_by_class_and_spec(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed(session)

    body = await tournament(client, format="four_roles")

    assert lists(body) == {
        "tank": ["Tank1", "Tank2", "Both"],
        "healer": ["Heal1", "Both"],
        "melee": ["MeleeDK", "Rogue"],  # frost of a death knight
        "ranged": ["FrostMage", "Shadow"],  # frost of a mage
    }


async def test_top_limits_every_list(client: AsyncClient, session: AsyncSession) -> None:
    await seed(session)

    body = await tournament(client, top=1)

    assert lists(body) == {"tank": ["Tank1"], "healer": ["Heal1"], "dps": ["FrostMage"]}


async def test_an_empty_category_is_still_listed(
    client: AsyncClient, session: AsyncSession
) -> None:
    fortress = await add_guild(session, "Фортеця")
    await add_player(
        session, "OnlyTank", guild_id=fortress, class_name="Monk", spec="Brewmaster",
        score_all=2000, score_tank=2000,
    )  # fmt: skip
    await session.commit()

    body = await tournament(client)

    assert lists(body) == {"tank": ["OnlyTank"], "healer": [], "dps": []}


async def test_bad_requests(client: AsyncClient, session: AsyncSession) -> None:
    await seed(session)

    unknown = await client.get("/tournament", params={**QUERY, "guild": "Nobody"})
    region = await client.get("/tournament", params={**QUERY, "region": "xx"})
    too_big = await client.get("/tournament", params={**QUERY, "top": 21})
    bad_format = await client.get("/tournament", params={**QUERY, "format": "five_roles"})

    assert unknown.status_code == 404
    assert region.status_code == 422
    assert too_big.status_code == 422
    assert bad_format.status_code == 422
