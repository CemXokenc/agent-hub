"""The worker jobs call the sync use cases (no Redis needed here)."""

from datetime import date
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.modules.assistant.report import previous_week
from app.modules.wow.models import SyncRun
from app.worker import (
    WorkerSettings,
    sync_characters_job,
    sync_cutoffs_job,
    sync_guilds_job,
    sync_raid_progress_job,
    weekly_audit_job,
)
from app.worker_constants import CTX_CLIENT, CTX_SESSIONS


async def test_jobs_record_sync_runs(session_factory: async_sessionmaker[AsyncSession]) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(500))
    async with httpx.AsyncClient(transport=transport) as client:
        ctx = {CTX_SESSIONS: session_factory, CTX_CLIENT: client}

        assert await sync_guilds_job(ctx) == "success"  # nothing tracked: nothing to do
        assert await sync_characters_job(ctx) == "success"
        assert await sync_cutoffs_job(ctx) == "success"  # no season stored: nothing to do
        assert await sync_raid_progress_job(ctx) == "success"

    async with session_factory() as session:
        kinds = await session.scalars(select(SyncRun.kind).order_by(SyncRun.id))
        assert list(kinds) == ["guilds", "characters", "cutoffs", "raid_progress"]


async def test_the_audit_job_writes_the_report_of_the_previous_week(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "reports_dir", tmp_path)
    week = previous_week(date.today())

    name = await weekly_audit_job({CTX_SESSIONS: session_factory})

    assert name == f"{week.first}_{week.last}.md"
    assert "Turns: 0" in (tmp_path / name).read_text(encoding="utf-8")


def _at(value: set[int] | int | None) -> int:
    """A cron field that is one fixed number."""
    assert isinstance(value, int)
    return value


def test_the_schedule() -> None:
    jobs = {job.name: job for job in WorkerSettings.cron_jobs}

    cutoffs = jobs["cron:sync_cutoffs_job"]
    guilds = jobs["cron:sync_guilds_job"]
    assert (_at(cutoffs.hour), _at(cutoffs.minute)) == (7, 0)
    assert (_at(guilds.hour), _at(guilds.minute)) == (7, 15)
    audit = jobs["cron:weekly_audit_job"]
    assert (audit.weekday, _at(audit.hour), _at(audit.minute)) == ("mon", 8, 0)
    passes = sorted(
        (_at(job.hour), _at(job.minute))
        for name, job in jobs.items()
        if name.startswith("sync_characters_")
    )
    assert passes == [(3, 30), (9, 0), (14, 30)]
    assert all(job.timeout_s == 5 * 3600 for name, job in jobs.items() if "characters" in name)
    raid = jobs["cron:sync_raid_progress_job"]
    assert raid.hour == {20, 21, 22, 23, 0, 1, 2}  # the raid hours, the last run is at 02:40
    assert raid.minute == {0, 20, 40}
    # One pass takes about 3.5 hours: none may run into the raid window of 20:00-03:00.
    assert all(hour * 60 + minute + 5 * 60 <= 20 * 60 for hour, minute in passes)
