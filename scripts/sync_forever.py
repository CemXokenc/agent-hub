"""Sync WoW Forever now: world ranks and bosses (raider.io), then pulls (Warcraft Logs).

Usage: uv run python -m scripts.sync_forever [--full]
--full reads all reports again. The worker calls the same functions.
"""

import argparse
import asyncio
import logging

from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.integrations.constants import RAIDER_IO_FOREVER_BASE_URL
from app.integrations.raider_io import make_client
from app.integrations.warcraftlogs import WarcraftLogsClient, make_wcl_http
from app.modules.wow.forever import forget_watermarks, get_progress
from app.modules.wow.models import SyncRun
from app.modules.wow.sync import sync_forever


def report(run: SyncRun) -> None:
    print(f"{run.kind}: {run.status} ({run.items_ok} ok, {run.items_failed} failed)")
    for failure in run.details:
        print(f"  {failure['guild']}: {failure['error']}")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    secret = settings.wcl_client_secret.get_secret_value()
    try:
        if args.full:
            async with SessionLocal.begin() as session:
                await forget_watermarks(session)
        async with make_client(RAIDER_IO_FOREVER_BASE_URL) as client, make_wcl_http() as http:
            wcl = None
            if settings.wcl_client_id and secret:
                wcl = WarcraftLogsClient(http, settings.wcl_client_id, secret)
            for run in await sync_forever(SessionLocal, client, wcl):
                report(run)
        if wcl is None:
            print("WCL_CLIENT_ID / WCL_CLIENT_SECRET are not set: no logs")
        else:
            print(f"WCL points left this hour: {wcl.points_left}")
        async with SessionLocal() as session:
            progress = await get_progress(session, limit=1, offset=0)
        for raid in progress.raids:
            print(f"{raid.short_name} = {raid.name}: {raid.bosses} bosses")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
