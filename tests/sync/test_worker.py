"""The worker jobs call the sync use cases (no Redis needed here)."""

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.wow.models import SyncRun
from app.worker import WorkerSettings, sync_characters_job, sync_guilds_job


async def test_jobs_record_sync_runs(session_factory: async_sessionmaker[AsyncSession]) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(500))
    async with httpx.AsyncClient(transport=transport) as client:
        ctx = {"sessions": session_factory, "client": client}

        assert await sync_guilds_job(ctx) == "success"  # nothing tracked: nothing to do
        assert await sync_characters_job(ctx) == "success"

    async with session_factory() as session:
        kinds = await session.scalars(select(SyncRun.kind).order_by(SyncRun.id))
        assert list(kinds) == ["guilds", "characters"]


def test_the_schedule() -> None:
    guilds, characters = WorkerSettings.cron_jobs

    assert (guilds.hour, guilds.minute) == (5, 30)
    assert (characters.hour, characters.minute) == ({0, 6, 12, 18}, 0)
    assert characters.timeout_s == 5 * 3600
