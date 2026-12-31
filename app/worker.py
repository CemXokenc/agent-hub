"""Background worker: the raider.io syncs and the weekly audit of the assistant, on a schedule.

Run from the project root (needs Redis, see docker-compose.yml):
    uv run arq app.worker.WorkerSettings

Run ONE worker only: the raider.io request budget lives inside the process. For the same reason
do not run scripts.sync_all / scripts.sync_characters while the worker is running.
"""

import logging
from datetime import date
from typing import Any

from arq import cron
from arq.connections import RedisSettings
from arq.constants import in_progress_key_prefix

from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.integrations.constants import RAIDER_IO_FOREVER_BASE_URL
from app.integrations.raider_io import make_client
from app.integrations.warcraftlogs import WarcraftLogsClient, make_wcl_http
from app.modules.assistant.report import previous_week, write_report
from app.modules.wow.forever import forget_watermarks
from app.modules.wow.sync import (
    sync_characters,
    sync_forever_logs,
    sync_forever_ranks,
    sync_raid_progress,
    sync_season_cutoffs,
    sync_tracked_guilds,
)
from app.worker_constants import (
    AUDIT_JOB_ID,
    AUDIT_TIME,
    AUDIT_WEEKDAY,
    CHARACTERS_JOB_ID,
    CHARACTERS_TIMEOUT_S,
    CHARACTERS_TIMES,
    CTX_CLIENT,
    CTX_SESSIONS,
    CUTOFFS_JOB_ID,
    CUTOFFS_TIME,
    FOREVER_HOURS,
    FOREVER_JOB_ID,
    FOREVER_MINUTE,
    FOREVER_RESET_JOB_ID,
    FOREVER_RESET_TIME,
    FOREVER_RESET_WEEKDAY,
    GUILDS_JOB_ID,
    GUILDS_TIME,
    JOB_TIMEOUT_S,
    LOG_FORMAT,
    RAID_HOURS,
    RAID_MINUTES,
    RAID_PROGRESS_JOB_ID,
)

Context = dict[str, Any]


async def startup(ctx: Context) -> None:
    # arq only configures its own logger; without this our sync messages would be invisible.
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    app_logger = logging.getLogger("app")
    app_logger.addHandler(handler)
    app_logger.setLevel(logging.INFO)
    # A worker that was killed leaves its "job in progress" lock in Redis, which would block the
    # schedule until the job timeout expires. We run a single worker, so at startup any lock is
    # stale.
    await ctx["redis"].delete(
        *(
            in_progress_key_prefix + job_id
            for job_id in (
                GUILDS_JOB_ID,
                CHARACTERS_JOB_ID,
                CUTOFFS_JOB_ID,
                RAID_PROGRESS_JOB_ID,
                AUDIT_JOB_ID,
            )
        )
    )
    ctx[CTX_SESSIONS] = SessionLocal
    ctx[CTX_CLIENT] = make_client()  # one client = one request budget for all jobs


async def shutdown(ctx: Context) -> None:
    await ctx[CTX_CLIENT].aclose()
    await engine.dispose()


async def sync_guilds_job(ctx: Context) -> str:
    run = await sync_tracked_guilds(ctx[CTX_SESSIONS], ctx[CTX_CLIENT])
    return run.status


async def sync_characters_job(ctx: Context) -> str:
    """One pass over all characters. If it is cut short, the rest goes first next time."""
    run = await sync_characters(ctx[CTX_SESSIONS], ctx[CTX_CLIENT], limit=None)
    return run.status


async def sync_cutoffs_job(ctx: Context) -> str:
    run = await sync_season_cutoffs(ctx[CTX_SESSIONS], ctx[CTX_CLIENT])
    return run.status


async def sync_raid_progress_job(ctx: Context) -> str:
    run = await sync_raid_progress(ctx[CTX_SESSIONS], ctx[CTX_CLIENT])
    return run.status


logger = logging.getLogger(__name__)


async def sync_forever_job(ctx: Context) -> str:
    async with make_client(RAIDER_IO_FOREVER_BASE_URL) as client:
        ranks = await sync_forever_ranks(ctx[CTX_SESSIONS], client)
    secret = settings.wcl_client_secret.get_secret_value()
    if not settings.wcl_client_id or not secret:
        logger.warning("WCL_CLIENT_ID / WCL_CLIENT_SECRET are not set: no Forever logs")
        return ranks.status
    async with make_wcl_http() as http:
        wcl = WarcraftLogsClient(http, settings.wcl_client_id, secret)
        logs = await sync_forever_logs(ctx[CTX_SESSIONS], wcl)
    return f"{ranks.status}, {logs.status}"


async def reset_forever_logs_job(ctx: Context) -> str:
    async with ctx[CTX_SESSIONS].begin() as session:
        await forget_watermarks(session)
    return "done"


async def weekly_audit_job(ctx: Context) -> str:
    """The report of the week that has just ended."""
    week = previous_week(date.today())
    path = await write_report(ctx[CTX_SESSIONS], settings.reports_dir, week)
    return path.name


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    on_startup = startup
    on_shutdown = shutdown
    # No `timezone`: schedules use the local time of the machine (its offset at worker start,
    # so restart the worker after a daylight saving change).
    max_jobs = 1  # one job at a time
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
        cron(sync_forever_job, hour=FOREVER_HOURS, minute=FOREVER_MINUTE, job_id=FOREVER_JOB_ID),
        cron(
            reset_forever_logs_job,
            weekday=FOREVER_RESET_WEEKDAY,
            hour=FOREVER_RESET_TIME[0],
            minute=FOREVER_RESET_TIME[1],
            job_id=FOREVER_RESET_JOB_ID,
        ),
        cron(
            weekly_audit_job,
            weekday=AUDIT_WEEKDAY,
            hour=AUDIT_TIME[0],
            minute=AUDIT_TIME[1],
            job_id=AUDIT_JOB_ID,
        ),
        # Three passes over all characters; one pass takes about 3.5 hours.
        *(
            cron(
                sync_characters_job,
                name=f"{CHARACTERS_JOB_ID}_{hour:02}{minute:02}",
                hour=hour,
                minute=minute,
                job_id=CHARACTERS_JOB_ID,
                timeout=CHARACTERS_TIMEOUT_S,
            )
            for hour, minute in CHARACTERS_TIMES
        ),
    ]
