"""GET /raids and GET /raids/progress."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.raid_progress import upsert_raid_progress
from app.modules.wow.raids import CURRENT_RAID, RAIDS, RaidDifficulty
from app.modules.wow.schemas import GuildCreate
from app.modules.wow.service import upsert_guild


async def add(
    session: AsyncSession,
    name: str,
    difficulty: RaidDifficulty,
    killed: int,
    rank: int | None,
    *,
    raid: str = CURRENT_RAID.slug,
    pulls: int | None = None,
    best: float | None = None,
) -> None:
    guild = await upsert_guild(
        session, GuildCreate(region="eu", realm_slug="tarren-mill", name=name)
    )
    await upsert_raid_progress(
        session,
        guild_id=guild.id,
        raid_slug=raid,
        difficulty=difficulty,
        bosses_killed=killed,
        bosses_total=9,
        world_rank=rank,
        pulls=pulls,
        best_percent=best,
    )


async def test_the_raids_are_listed_with_the_current_one_marked(client: AsyncClient) -> None:
    response = await client.get("/raids")

    assert response.status_code == 200
    raids = response.json()
    assert [raid["slug"] for raid in raids] == [raid.slug for raid in RAIDS]
    assert [raid["slug"] for raid in raids if raid["is_current"]] == [CURRENT_RAID.slug]


async def test_the_ranking_puts_mythic_first_then_bosses_then_rank(
    client: AsyncClient, session: AsyncSession
) -> None:
    mythic, heroic, normal = RaidDifficulty.MYTHIC, RaidDifficulty.HEROIC, RaidDifficulty.NORMAL
    await add(session, "Heroic9", heroic, 9, 50)
    await add(session, "Mythic1", mythic, 1, 400, pulls=120, best=64.5)
    await add(session, "Mythic1Better", mythic, 1, 300)
    await add(session, "Mythic1Unranked", mythic, 1, None)
    await add(session, "Mythic3", mythic, 3, 900)
    await add(session, "Normal9", normal, 9, 1)
    await add(session, "Elsewhere", mythic, 9, 1, raid=RAIDS[0].slug)
    await session.commit()

    response = await client.get("/raids/progress")

    body = response.json()
    assert response.status_code == 200
    assert [e["guild_name"] for e in body["entries"]] == [
        "Mythic3", "Mythic1Better", "Mythic1", "Mythic1Unranked", "Heroic9", "Normal9",
    ]  # fmt: skip
    assert body["raid"] == {
        "slug": CURRENT_RAID.slug,
        "name": CURRENT_RAID.name,
        "is_current": True,
    }
    assert body["total"] == 6
    assert body["updated_at"] is not None
    third = body["entries"][2]
    assert (third["pulls"], third["best_percent"], third["world_rank"]) == (120, 64.5, 400)
    assert (third["bosses_killed"], third["bosses_total"], third["difficulty"]) == (1, 9, "mythic")


async def test_another_raid_a_limit_and_errors(client: AsyncClient, session: AsyncSession) -> None:
    await add(session, "Old", RaidDifficulty.MYTHIC, 9, 1, raid=RAIDS[0].slug)
    await add(session, "New", RaidDifficulty.HEROIC, 1, 100)
    await add(session, "New2", RaidDifficulty.HEROIC, 2, 90)
    await session.commit()

    old = await client.get("/raids/progress", params={"raid": RAIDS[0].slug})
    limited = await client.get("/raids/progress", params={"limit": 1})
    unknown = await client.get("/raids/progress", params={"raid": "nothing"})
    too_many = await client.get("/raids/progress", params={"limit": 201})

    assert [e["guild_name"] for e in old.json()["entries"]] == ["Old"]
    assert old.json()["raid"]["is_current"] is False
    assert [e["guild_name"] for e in limited.json()["entries"]] == ["New2"]
    assert limited.json()["total"] == 2
    assert unknown.status_code == 404
    assert too_many.status_code == 422


async def test_no_data_yet(client: AsyncClient) -> None:
    body = (await client.get("/raids/progress")).json()

    assert (body["total"], body["updated_at"], body["entries"]) == (0, None, [])
