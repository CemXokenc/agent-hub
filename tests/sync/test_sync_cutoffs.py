"""The daily refresh of the top 0.1% and top 1% cutoffs."""

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.wow.models import SeasonCutoff, SyncStatus
from app.modules.wow.service import get_or_create_season
from app.modules.wow.sync import sync_season_cutoffs

Factory = async_sessionmaker[AsyncSession]
SILVER_GAP = 200.0


def cutoff_body(value: float) -> dict[str, object]:
    return {
        "cutoffs": {
            "p999": {"all": {"quantileMinValue": value}},
            "p990": {"all": {"quantileMinValue": value - SILVER_GAP}},
        }
    }


def fake(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url="https://raider.io/api/v1", transport=handler)


async def season(factory: Factory, slug: str) -> int:
    async with factory.begin() as session:
        return await get_or_create_season(session, game_version="retail", slug=slug)


async def stored(factory: Factory) -> dict[str, float]:
    async with factory() as session:
        rows = await session.execute(select(SeasonCutoff.region, SeasonCutoff.score_p999))
        return {region: score for region, score in rows}


async def test_every_region_of_the_current_season_is_stored(session_factory: Factory) -> None:
    await season(session_factory, "season-mn-1")
    await season(session_factory, "season-mn-2")  # the newest one is the current one
    requests: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        requests.append((params["season"], params["region"]))
        return httpx.Response(200, json=cutoff_body(3100.0 if params["region"] == "eu" else 3300.5))

    async with fake(httpx.MockTransport(handler)) as client:
        run = await sync_season_cutoffs(session_factory, client)

    assert run.status == SyncStatus.SUCCESS
    assert sorted(requests) == [("season-mn-2", "eu"), ("season-mn-2", "us")]
    assert await stored(session_factory) == {"eu": 3100.0, "us": 3300.5}
    async with session_factory() as session:
        silver = await session.scalars(
            select(SeasonCutoff.score_p990).order_by(SeasonCutoff.region)
        )
        assert list(silver) == [2900.0, 3100.5]


async def test_a_new_value_replaces_the_old_one(session_factory: Factory) -> None:
    await season(session_factory, "season-mn-2")
    for value in (3100.0, 3150.5):
        async with fake(
            httpx.MockTransport(lambda _, v=value: httpx.Response(200, json=cutoff_body(v)))
        ) as client:
            await sync_season_cutoffs(session_factory, client)

    assert await stored(session_factory) == {"eu": 3150.5, "us": 3150.5}


async def test_a_failed_region_keeps_its_previous_value(session_factory: Factory) -> None:
    await season(session_factory, "season-mn-2")
    async with fake(
        httpx.MockTransport(lambda _: httpx.Response(200, json=cutoff_body(3100.0)))
    ) as c:
        await sync_season_cutoffs(session_factory, c)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["region"] == "us":
            return httpx.Response(500)
        return httpx.Response(200, json=cutoff_body(3200.0))

    async with fake(httpx.MockTransport(handler)) as client:
        run = await sync_season_cutoffs(session_factory, client)

    assert run.status == SyncStatus.PARTIAL
    assert run.details[0]["cutoff"] == "season-mn-2/us"
    assert await stored(session_factory) == {"eu": 3200.0, "us": 3100.0}


async def test_without_any_season_nothing_is_requested(session_factory: Factory) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    async with fake(httpx.MockTransport(handler)) as client:
        run = await sync_season_cutoffs(session_factory, client)

    assert run.status == SyncStatus.SUCCESS
    assert run.items_total == 0
