"""Bulk sync of all tracked guilds: a fake raider.io against the real test database."""

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.wow.models import Character, Guild, SyncRun, SyncStatus
from app.modules.wow.schemas import GuildCreate
from app.modules.wow.service import track_guilds, upsert_guild
from app.modules.wow.sync import sync_tracked_guilds

SessionFactory = async_sessionmaker[AsyncSession]


class FakeRaiderIo:
    """Answers per guild name. A guild without a prepared answer gets a normal 200 response."""

    def __init__(self, **outcomes: int | Exception) -> None:
        self.outcomes = outcomes
        self.requested: list[str] = []  # guild names in the order they were requested

    def __call__(self, request: httpx.Request) -> httpx.Response:
        name = request.url.params["name"]
        self.requested.append(name)
        outcome = self.outcomes.get(name, 200)
        if isinstance(outcome, Exception):
            raise outcome
        if outcome != 200:
            return httpx.Response(outcome)
        payload = {
            "name": name,
            "members": [
                {"character": {"name": f"{name}Mage", "realm": "Hellscream", "class": "Mage"}},
                {"character": {"name": f"{name}Priest", "realm": "Hellscream", "class": "Priest"}},
            ],
        }
        return httpx.Response(200, json=payload)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url="https://raider.io/api/v1", transport=httpx.MockTransport(self)
        )


async def track(session_factory: SessionFactory, *names: str) -> None:
    async with session_factory.begin() as session:
        await track_guilds(
            session, [GuildCreate(region="eu", realm_slug="hellscream", name=n) for n in names]
        )


async def count(session_factory: SessionFactory, model: type[Character] | type[Guild]) -> int:
    async with session_factory() as session:
        return await session.scalar(select(func.count()).select_from(model)) or 0


async def test_syncs_only_tracked_guilds(session_factory: SessionFactory) -> None:
    await track(session_factory, "A", "B")
    async with session_factory.begin() as session:
        await upsert_guild(session, GuildCreate(region="eu", realm_slug="hellscream", name="Skip"))
    fake = FakeRaiderIo()

    async with fake.client() as client:
        run = await sync_tracked_guilds(session_factory, client)

    assert run.status == SyncStatus.SUCCESS
    assert (run.guilds_total, run.guilds_ok, run.guilds_failed) == (2, 2, 0)
    assert run.finished_at is not None
    assert fake.requested == ["A", "B"]  # the untracked guild is never requested
    assert await count(session_factory, Character) == 4
    async with session_factory() as session:
        synced = {
            name: stamp
            for name, stamp in (
                await session.execute(select(Guild.name, Guild.last_synced_at))
            ).all()
        }
    assert synced["A"] is not None
    assert synced["B"] is not None
    assert synced["Skip"] is None


async def test_one_failing_guild_does_not_stop_the_others(session_factory: SessionFactory) -> None:
    await track(session_factory, "A", "Missing", "C")
    fake = FakeRaiderIo(Missing=404)

    async with fake.client() as client:
        run = await sync_tracked_guilds(session_factory, client)

    assert run.status == SyncStatus.PARTIAL
    assert (run.guilds_ok, run.guilds_failed) == (2, 1)
    assert fake.requested == ["A", "Missing", "C"]  # C was still synced after the failure
    [failure] = run.details
    assert failure["guild"] == "eu/hellscream/Missing"
    assert "not found" in failure["error"]
    assert await count(session_factory, Character) == 4  # A and C saved, Missing skipped


async def test_failed_guild_keeps_its_previous_members(session_factory: SessionFactory) -> None:
    await track(session_factory, "A")
    async with FakeRaiderIo().client() as client:
        await sync_tracked_guilds(session_factory, client)

    async with FakeRaiderIo(A=503).client() as client:  # raider.io breaks on the second run
        run = await sync_tracked_guilds(session_factory, client)

    assert run.status == SyncStatus.FAILED  # nothing succeeded in this run...
    assert await count(session_factory, Character) == 2  # ...but nothing was lost either


async def test_aborts_after_too_many_consecutive_failures(session_factory: SessionFactory) -> None:
    await track(session_factory, "A", "B", "C", "D")
    fake = FakeRaiderIo(A=500, B=500, C=500, D=500)

    async with fake.client() as client:
        run = await sync_tracked_guilds(session_factory, client, max_consecutive_failures=2)

    assert run.status == SyncStatus.FAILED
    assert run.error is not None
    assert "Aborted" in run.error
    assert fake.requested == ["A", "B"]  # C and D were not even attempted
    assert run.guilds_failed == 2


async def test_a_success_resets_the_failure_streak(session_factory: SessionFactory) -> None:
    await track(session_factory, "A", "B", "C")
    fake = FakeRaiderIo(A=500, C=500)  # fail, ok, fail: never two in a row

    async with fake.client() as client:
        run = await sync_tracked_guilds(session_factory, client, max_consecutive_failures=2)

    assert run.status == SyncStatus.PARTIAL
    assert fake.requested == ["A", "B", "C"]


async def test_unexpected_error_still_finalizes_the_run(session_factory: SessionFactory) -> None:
    await track(session_factory, "A")
    fake = FakeRaiderIo(A=RuntimeError("bug"))

    async with fake.client() as client:
        with pytest.raises(RuntimeError, match="bug"):
            await sync_tracked_guilds(session_factory, client)

    async with session_factory() as session:
        run = (await session.execute(select(SyncRun))).scalar_one()
    assert run.status == SyncStatus.FAILED  # not stuck in "running" forever
    assert run.error is not None
    assert "RuntimeError" in run.error
    assert run.finished_at is not None


async def test_no_tracked_guilds(session_factory: SessionFactory) -> None:
    fake = FakeRaiderIo()

    async with fake.client() as client:
        run = await sync_tracked_guilds(session_factory, client)

    assert run.status == SyncStatus.SUCCESS
    assert run.guilds_total == 0
    assert fake.requested == []
