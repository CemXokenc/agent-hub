"""Background worker: runs the raider.io syncs on a schedule.

Run from the project root (needs Redis, see docker-compose.yml):
    uv run arq app.worker.WorkerSettings

Run ONE worker only: the raider.io request budget lives inside the process. For the same reason
do not run scripts.sync_all / scripts.sync_characters while the worker is running.
"""

import logging
from typing import Any

from arq import cron
from arq.connections import RedisSettings
from arq.constants import in_progress_key_prefix

from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.integrations.raider_io import make_client
from app.modules.wow.sync import (
    sync_characters,
    sync_raid_progress,
    sync_season_cutoffs,
    sync_tracked_guilds,
)
from app.worker_constants import (
    CHARACTERS_TIMEOUT_S,
    CHARACTERS_TIMES,
    CUTOFFS_TIME,
    GUILDS_TIME,
    JOB_TIMEOUT_S,
    RAID_HOURS,
    RAID_MINUTES,
)

Context = dict[str, Any]

GUILDS_JOB_ID = "sync_guilds"
CHARACTERS_JOB_ID = "sync_characters"
CUTOFFS_JOB_ID = "sync_cutoffs"
RAID_PROGRESS_JOB_ID = "sync_raid_progress"


async def startup(ctx: Context) -> None:
    # arq only configures its own logger; without this our sync messages would be invisible.
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    app_logger = logging.getLogger("app")
    app_logger.addHandler(handler)
    app_logger.setLevel(logging.INFO)
    # A worker that was killed leaves its "job in progress" lock in Redis, which would block the
    # schedule until the job timeout expires. We run a single worker, so at startup any lock is
    # stale.
    await ctx["redis"].delete(
        *(
            in_progress_key_prefix + job_id
            for job_id in (GUILDS_JOB_ID, CHARACTERS_JOB_ID, CUTOFFS_JOB_ID, RAID_PROGRESS_JOB_ID)
        )
    )
    ctx["sessions"] = SessionLocal
    ctx["client"] = make_client()  # one client = one request budget for all jobs


async def shutdown(ctx: Context) -> None:
    await ctx["client"].aclose()
    await engine.dispose()


async def sync_guilds_job(ctx: Context) -> str:
    run = await sync_tracked_guilds(ctx["sessions"], ctx["client"])
    return run.status


async def sync_characters_job(ctx: Context) -> str:
    """One pass over all characters. If it is cut short, the rest goes first next time."""
    run = await sync_characters(ctx["sessions"], ctx["client"], limit=None)
    return run.status


async def sync_cutoffs_job(ctx: Context) -> str:
    run = await sync_season_cutoffs(ctx["sessions"], ctx["client"])
    return run.status


async def sync_raid_progress_job(ctx: Context) -> str:
    run = await sync_raid_progress(ctx["sessions"], ctx["client"])
    return run.status


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    on_startup = startup
    on_shutdown = shutdown
    # No `timezone`: schedules use the local time of the machine (its offset at worker start,
    # so restart the worker after a daylight saving change).
    max_jobs = 1  # one sync at a time
    job_timeout = JOB_TIMEOUT_S
    # A fixed job_id means: do not queue a job again while the previous one is waiting or
    # running, so a slow raider.io cannot pile up a backlog.
    cron_jobs = [  # noqa: RUF012
        # The schedule (local time) keeps the raid window 20:00-03:00 free of long jobs.
        cron(sync_cutoffs_job, hour=CUTOFFS_TIME[0], minute=CUTOFFS_TIME[1], job_id=CUTOFFS_JOB_ID),
        cron(sync_guilds_job, hour=GUILDS_TIME[0], minute=GUILDS_TIME[1], job_id=GUILDS_JOB_ID),
        cron(
            sync_raid_progress_job,
            hour=RAID_HOURS,
            minute=RAID_MINUTES,
            job_id=RAID_PROGRESS_JOB_ID,
        ),
        # Three passes over all characters; one pass takes about 3.5 hours.
        *(
            cron(
                sync_characters_job,
                name=f"sync_characters_{hour:02}{minute:02}",
                hour=hour,
                minute=minute,
                job_id=CHARACTERS_JOB_ID,
                timeout=CHARACTERS_TIMEOUT_S,
            )
            for hour, minute in CHARACTERS_TIMES
        ),
    ]
