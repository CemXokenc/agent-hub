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
from app.modules.wow.sync import sync_characters, sync_tracked_guilds

Context = dict[str, Any]

GUILDS_JOB_ID = "sync_guilds"
CHARACTERS_JOB_ID = "sync_characters"
# A full pass of ~19k characters takes about 3.5 hours at 190 requests per 120 s.
CHARACTERS_TIMEOUT_S = 5 * 3600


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
        in_progress_key_prefix + GUILDS_JOB_ID, in_progress_key_prefix + CHARACTERS_JOB_ID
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


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    on_startup = startup
    on_shutdown = shutdown
    # No `timezone`: schedules use the local time of the machine (its offset at worker start,
    # so restart the worker after a daylight saving change).
    max_jobs = 1  # one sync at a time
    job_timeout = 3600  # arq's default (300 s) is too short for a sync
    # A fixed job_id means: do not queue a job again while the previous one is waiting or
    # running, so a slow raider.io cannot pile up a backlog.
    cron_jobs = [  # noqa: RUF012
        cron(sync_guilds_job, hour=5, minute=30, job_id=GUILDS_JOB_ID),
        cron(
            sync_characters_job,
            hour={0, 6, 12, 18},
            minute=0,
            job_id=CHARACTERS_JOB_ID,
            timeout=CHARACTERS_TIMEOUT_S,
        ),
    ]
