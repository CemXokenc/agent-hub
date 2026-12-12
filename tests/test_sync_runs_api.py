from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import SyncRun, SyncStatus
from app.modules.wow.schemas import GuildCreate
from app.modules.wow.service import track_guilds, upsert_guild


async def test_sync_runs_newest_first(client: AsyncClient, session: AsyncSession) -> None:
    for day, status in [(1, SyncStatus.SUCCESS), (3, SyncStatus.PARTIAL), (2, SyncStatus.FAILED)]:
        session.add(
            SyncRun(
                kind="guilds",
                status=status.value,
                started_at=datetime(2026, 12, day, tzinfo=UTC),
                guilds_total=10,
                guilds_ok=7,
                guilds_failed=3,
                details=[{"guild": "eu/x/y", "error": "boom"}],
            )
        )
    await session.commit()

    response = await client.get("/sync-runs")

    assert response.status_code == 200
    runs = response.json()
    assert [run["status"] for run in runs] == ["partial", "failed", "success"]
    assert runs[0]["details"] == [{"guild": "eu/x/y", "error": "boom"}]
    assert {"id", "kind", "started_at", "finished_at", "guilds_total", "error"} <= runs[0].keys()


async def test_sync_runs_limit(client: AsyncClient, session: AsyncSession) -> None:
    for _ in range(3):
        session.add(SyncRun(kind="guilds", status=SyncStatus.SUCCESS.value))
    await session.commit()

    response = await client.get("/sync-runs", params={"limit": 2})

    assert len(response.json()) == 2


async def test_guilds_tracked_filter_and_new_fields(
    client: AsyncClient, session: AsyncSession
) -> None:
    await upsert_guild(session, GuildCreate(region="eu", realm_slug="x", name="Untracked"))
    await track_guilds(session, [GuildCreate(region="eu", realm_slug="x", name="Tracked")])
    await session.commit()

    tracked = (await client.get("/guilds", params={"tracked": "true"})).json()
    untracked = (await client.get("/guilds", params={"tracked": "false"})).json()

    assert [g["name"] for g in tracked] == ["Tracked"]
    assert tracked[0]["is_tracked"] is True
    assert tracked[0]["last_synced_at"] is None
    assert [g["name"] for g in untracked] == ["Untracked"]
