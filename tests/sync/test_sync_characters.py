"""Per-character sync: scores with history, guild link, missing characters and the queue."""

from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.wow.models import (
    Character,
    CharacterScore,
    CharacterScoreHistory,
    Season,
    SyncStatus,
)
from app.modules.wow.schemas import CharacterCreate, GuildCreate
from app.modules.wow.service import upsert_characters, upsert_guild
from app.modules.wow.sync import add_character, sync_characters

Factory = async_sessionmaker[AsyncSession]


def profile(score: float = 0, guild: dict[str, str] | None = None) -> dict[str, Any]:
    scores = {"all": score, "dps": 0, "healer": 0, "tank": score, "spec_2": score}
    return {
        "name": "Kodidru",
        "realm": "Tarren Mill",
        "class": "Druid",
        "active_spec_name": "Guardian",
        "guild": guild,
        "mythic_plus_scores_by_season": [{"season": "season-mn-2", "scores": scores}],
    }


def fake(*answers: httpx.Response) -> httpx.AsyncClient:
    """raider.io giving the answers one after another."""
    queue = iter(answers)
    return httpx.AsyncClient(
        base_url="https://raider.io/api/v1",
        transport=httpx.MockTransport(lambda _: next(queue)),
    )


def ok(**kwargs: Any) -> httpx.Response:
    return httpx.Response(200, json=profile(**kwargs))


async def add(factory: Factory, *names: str, guild: GuildCreate | None = None) -> int | None:
    async with factory.begin() as session:
        guild_id = (await upsert_guild(session, guild)).id if guild else None
        await upsert_characters(
            session,
            guild_id,
            [CharacterCreate(region="eu", realm_slug="tarren-mill", name=n) for n in names],
        )
        return guild_id


async def stored(factory: Factory, name: str = "Kodidru") -> Character:
    async with factory() as session:
        return (await session.scalars(select(Character).where(Character.name == name))).one()


async def test_history_grows_only_when_a_score_changes(session_factory: Factory) -> None:
    await add(session_factory, "Kodidru")

    for score in (4143.3, 4143.3, 4200.0):
        async with fake(ok(score=score)) as client:
            run = await sync_characters(session_factory, client)

    assert run.status == SyncStatus.SUCCESS
    async with session_factory() as session:
        current = (await session.scalars(select(CharacterScore))).one()
        history = await session.scalars(
            select(CharacterScoreHistory.score_all).order_by(CharacterScoreHistory.id)
        )
        season = (await session.scalars(select(Season))).one()
        assert (current.score_all, current.score_spec_2, current.score_dps) == (4200, 4200, 0)
        assert list(history) == [4143.3, 4200.0]
        assert season.slug == "season-mn-2"


async def test_a_character_without_a_score_gets_no_score_rows(session_factory: Factory) -> None:
    await add(session_factory, "Kodidru")

    async with fake(ok()) as client:
        await sync_characters(session_factory, client)

    async with session_factory() as session:
        assert list(await session.scalars(select(CharacterScore))) == []
    assert (await stored(session_factory)).last_synced_at is not None


async def test_guild_link_follows_the_profile(session_factory: Factory) -> None:
    home = GuildCreate(region="eu", realm_slug="quelthalas", name="Grim")
    guild_id = await add(session_factory, "Kodidru", guild=home)

    async with fake(ok(guild={"name": "Grim", "realm": "Quel'Thalas"})) as client:
        await sync_characters(session_factory, client)
    assert (await stored(session_factory)).guild_id == guild_id

    async with fake(ok()) as client:
        await sync_characters(session_factory, client)
    assert (await stored(session_factory)).guild_id is None


async def test_missing_character_is_marked_and_later_recovers(session_factory: Factory) -> None:
    await add(session_factory, "Kodidru")
    gone = {"statusCode": 400, "message": "Could not find requested character"}

    async with fake(httpx.Response(400, json=gone)) as client:
        run = await sync_characters(session_factory, client)
    missing = await stored(session_factory)
    assert (run.items_ok, run.items_failed) == (1, 0)
    assert missing.missing_since is not None
    assert missing.last_synced_at is None

    async with fake(ok()) as client:
        await sync_characters(session_factory, client)
    assert (await stored(session_factory)).missing_since is None


def private() -> httpx.Response:
    return httpx.Response(
        403, json={"statusCode": 403, "error": "Forbidden", "message": "Profile is private"}
    )


async def test_a_private_profile_is_not_a_failure(session_factory: Factory) -> None:
    await add(session_factory, "Hidden", "Kodidru")

    async with fake(private(), ok()) as client:
        run = await sync_characters(session_factory, client)

    assert run.status == SyncStatus.SUCCESS
    assert (run.items_ok, run.items_failed, run.details) == (2, 0, [])
    hidden = await stored(session_factory, "Hidden")
    assert hidden.sync_attempted_at is not None  # asked, so it goes to the back of the queue
    assert (hidden.last_synced_at, hidden.missing_since) == (None, None)
    assert (await stored(session_factory)).last_synced_at is not None


async def test_private_profiles_never_abort_the_run(session_factory: Factory) -> None:
    await add(session_factory, "A1", "A2", "A3", "Kodidru")

    async with fake(private(), private(), private(), ok()) as client:
        run = await sync_characters(session_factory, client, max_consecutive_failures=2)

    assert (run.status, run.error, run.items_ok) == (SyncStatus.SUCCESS, None, 4)
    assert (await stored(session_factory)).last_synced_at is not None


async def test_a_private_profile_moves_to_the_back_of_the_queue(session_factory: Factory) -> None:
    await add(session_factory, "Hidden", "Kodidru")

    async with fake(private()) as client:
        await sync_characters(session_factory, client, limit=1)
    async with fake(ok()) as client:  # the next run reaches the character behind it
        await sync_characters(session_factory, client, limit=1)

    assert (await stored(session_factory)).last_synced_at is not None
    assert (await stored(session_factory, "Hidden")).last_synced_at is None


async def test_a_profile_that_is_opened_later_is_synced(session_factory: Factory) -> None:
    await add(session_factory, "Kodidru")

    async with fake(private()) as client:
        await sync_characters(session_factory, client)
    assert (await stored(session_factory)).last_synced_at is None

    async with fake(ok(score=3000)) as client:
        await sync_characters(session_factory, client)
    assert (await stored(session_factory)).last_synced_at is not None


async def test_any_other_403_is_still_a_failure(session_factory: Factory) -> None:
    await add(session_factory, "Kodidru")

    async with fake(httpx.Response(403, json={"message": "Forbidden"})) as client:
        run = await sync_characters(session_factory, client)

    assert (run.status, run.items_failed) == (SyncStatus.FAILED, 1)
    assert run.details[0]["error"].startswith("raider.io returned 403")


async def test_a_failing_character_moves_to_the_back_of_the_queue(
    session_factory: Factory,
) -> None:
    await add(session_factory, "Broken", "Kodidru")

    async with fake(httpx.Response(500)) as client:
        first = await sync_characters(session_factory, client, limit=1)
    async with fake(ok()) as client:
        await sync_characters(session_factory, client, limit=1)

    assert first.status == SyncStatus.FAILED
    assert first.details[0]["character"] == "eu/tarren-mill/Broken"
    assert (await stored(session_factory)).last_synced_at is not None
    assert (await stored(session_factory, "Broken")).last_synced_at is None


async def test_repeated_failures_abort_the_run(session_factory: Factory) -> None:
    await add(session_factory, "A1", "A2", "A3")

    async with fake(httpx.Response(500), httpx.Response(500)) as client:
        run = await sync_characters(session_factory, client, max_consecutive_failures=2)

    assert run.status == SyncStatus.FAILED
    assert run.items_failed == 2
    assert (await stored(session_factory, "A3")).sync_attempted_at is None


GRIM = GuildCreate(region="eu", realm_slug="hellscream", name="Grim")
AREY = GuildCreate(region="eu", realm_slug="hellscream", name="Arey")
IN_AREY = {"name": "Arey", "realm": "Hellscream"}
IN_GRIM = {"name": "Grim", "realm": "Hellscream"}


async def test_a_stale_roster_does_not_override_the_profile(session_factory: Factory) -> None:
    await add(session_factory, "Kodidru", guild=GRIM)
    async with session_factory.begin() as session:
        arey_id = (await upsert_guild(session, AREY)).id
    async with fake(ok(guild=IN_AREY)) as client:
        await sync_characters(session_factory, client)

    await add(session_factory, "Kodidru", guild=GRIM)  # Grim's roster still lists the character

    assert (await stored(session_factory)).guild_id == arey_id


async def test_a_roster_links_a_character_missing_on_raider_io(session_factory: Factory) -> None:
    await add(session_factory, "Kodidru")
    async with fake(ok()) as client:
        await sync_characters(session_factory, client)
    async with fake(httpx.Response(404)) as client:
        await sync_characters(session_factory, client)

    grim_id = await add(session_factory, "Kodidru", guild=GRIM)

    assert (await stored(session_factory)).guild_id == grim_id


async def test_add_character_overrides_a_verified_guild(session_factory: Factory) -> None:
    await add(session_factory, "Kodidru", guild=GRIM)
    async with fake(ok(guild={"name": "Grim", "realm": "Hellscream"})) as client:
        await sync_characters(session_factory, client)

    async with fake(ok()) as client, session_factory.begin() as session:
        await add_character(session, client, region="eu", realm="tarren-mill", name="Kodidru")

    assert (await stored(session_factory)).guild_id is None


async def test_per_guild_takes_the_first_characters_of_every_guild(
    session_factory: Factory,
) -> None:
    await add(session_factory, "A1", "A2", "A3", guild=GRIM)
    await add(session_factory, "B1", "B2", "B3", guild=AREY)
    await add(session_factory, "Loner")  # no guild: skipped in this mode
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.params["name"])
        return httpx.Response(200, json=profile())

    async with httpx.AsyncClient(
        base_url="https://raider.io/api/v1", transport=httpx.MockTransport(handler)
    ) as client:
        run = await sync_characters(session_factory, client, limit=None, per_guild=2)

    assert sorted(requested) == ["A1", "A2", "B1", "B2"]
    assert run.items_total == 4


async def test_per_guild_continues_with_the_next_characters_on_a_rerun(
    session_factory: Factory,
) -> None:
    await add(session_factory, "A1", "A2", "A3", guild=GRIM)
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.params["name"])
        return httpx.Response(200, json=profile(guild=IN_GRIM))

    async with httpx.AsyncClient(
        base_url="https://raider.io/api/v1", transport=httpx.MockTransport(handler)
    ) as client:
        await sync_characters(session_factory, client, limit=None, per_guild=2)
        await sync_characters(session_factory, client, limit=None, per_guild=2)

    assert requested == ["A1", "A2", "A3", "A1"]
