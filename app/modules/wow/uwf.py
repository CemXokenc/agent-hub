"""Ukrainian World First history: results are entered by hand (file, CLI or API).

Like service.py, nothing here commits: the caller owns the transaction.
"""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import UwfKill, UwfSeason
from app.modules.wow.schemas import UwfKillCreate, UwfKillRead

KILL_IDENTITY: list[Any] = [
    UwfKill.season_id,
    UwfKill.region,
    UwfKill.realm_slug,
    func.lower(UwfKill.guild_name),
]


class UnknownSeasonError(Exception):
    """The season does not exist yet and no boss name was given to create it."""


async def _season_id(session: AsyncSession, data: UwfKillCreate) -> int:
    query = select(UwfSeason.id).where(
        UwfSeason.game_version == data.game_version,
        func.lower(UwfSeason.expansion) == data.expansion.lower(),
        UwfSeason.number == data.season,
    )
    season_id = await session.scalar(query)
    if season_id is not None:
        return season_id
    if data.boss is None:
        raise UnknownSeasonError(
            f"{data.expansion} season {data.season} is new: give the boss name to create it"
        )
    season = UwfSeason(
        game_version=data.game_version,
        expansion=data.expansion,
        number=data.season,
        boss=data.boss,
    )
    session.add(season)
    await session.flush()
    return season.id


async def save_kill(
    session: AsyncSession, data: UwfKillCreate, *, overwrite: bool = True
) -> tuple[int, bool]:
    """Store a result. Returns (id, created).

    `overwrite=True` (someone adds or corrects one result): an existing one takes the new values.
    `overwrite=False` (file import): an existing one is left untouched.
    """
    season_id = await _season_id(session, data)
    values = {
        "season_id": season_id,
        "region": data.region,
        "realm_slug": data.realm,
        "guild_name": data.guild_name,
        "world_rank": data.world_rank,
        "pulls": data.pulls,
        "progress": data.progress,
        "renamed_to_name": data.renamed_to_name,
        "renamed_to_realm_slug": data.renamed_to_realm,
    }
    existing = await session.scalar(
        select(UwfKill.id).where(
            UwfKill.season_id == season_id,
            UwfKill.region == data.region,
            UwfKill.realm_slug == data.realm,
            func.lower(UwfKill.guild_name) == data.guild_name.lower(),
        )
    )
    if existing is not None and not overwrite:
        return existing, False
    # ON CONFLICT keeps this safe if someone else inserts the same result in the meantime.
    new_row = insert(UwfKill).values(**values)
    # Only what was actually provided may replace stored values.
    changes = {
        key: value for key, value in values.items() if value is not None and key != "season_id"
    }
    statement = new_row.on_conflict_do_update(
        index_elements=KILL_IDENTITY, set_={**changes, "updated_at": func.now()}
    ).returning(UwfKill.id)
    kill_id = (await session.execute(statement)).scalar_one()
    return kill_id, existing is None


async def import_kills(session: AsyncSession, kills: Sequence[UwfKillCreate]) -> int:
    """Add the results that are not stored yet. Returns how many were added."""
    added = 0
    for kill in kills:
        _, created = await save_kill(session, kill, overwrite=False)
        added += created
    return added


async def list_kills(
    session: AsyncSession,
    *,
    game_version: str | None = None,
    expansion: str | None = None,
    season: int | None = None,
    kill_id: int | None = None,
) -> list[UwfKillRead]:
    """Seasons in chronological order, inside a season the best world rank first."""
    statement = select(UwfKill, UwfSeason).join(UwfSeason, UwfSeason.id == UwfKill.season_id)
    if game_version is not None:
        statement = statement.where(UwfSeason.game_version == game_version)
    if expansion is not None:
        statement = statement.where(func.lower(UwfSeason.expansion) == expansion.lower())
    if season is not None:
        statement = statement.where(UwfSeason.number == season)
    if kill_id is not None:
        statement = statement.where(UwfKill.id == kill_id)
    statement = statement.order_by(UwfSeason.id, UwfKill.world_rank, UwfKill.id)
    result = await session.execute(statement, execution_options={"populate_existing": True})
    return [
        UwfKillRead(
            id=kill.id,
            game_version=found.game_version,
            expansion=found.expansion,
            season=found.number,
            boss=found.boss,
            region=kill.region,
            realm_slug=kill.realm_slug,
            guild_name=kill.guild_name,
            world_rank=kill.world_rank,
            pulls=kill.pulls,
            progress=kill.progress,
            renamed_to_name=kill.renamed_to_name,
            renamed_to_realm_slug=kill.renamed_to_realm_slug,
        )
        for kill, found in result.all()
    ]


async def delete_kill(session: AsyncSession, kill_id: int) -> bool:
    """Remove a result entered by mistake. Returns False if there is no such result."""
    kill = await session.get(UwfKill, kill_id)
    if kill is None:
        return False
    await session.delete(kill)
    await session.flush()
    return True
