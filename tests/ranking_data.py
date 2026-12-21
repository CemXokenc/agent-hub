"""Seed helpers shared by the ranking and tournament tests."""

from collections.abc import Mapping

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Character
from app.modules.wow.schemas import CharacterCreate, GuildCreate
from app.modules.wow.service import (
    get_or_create_season,
    record_scores,
    upsert_characters,
    upsert_cutoff,
    upsert_guild,
)

SEASON = "season-mn-2"


async def add_guild(session: AsyncSession, name: str, realm: str = "howling-fjord") -> int:
    guild = await upsert_guild(session, GuildCreate(region="eu", realm_slug=realm, name=name))
    return guild.id


async def add_player_with(
    session: AsyncSession,
    name: str,
    *,
    guild_id: int | None,
    class_name: str,
    spec: str,
    scores: Mapping[str, float],
    region: str = "eu",
    season: str = SEASON,
) -> int:
    """A character with the given scores ({"score_all": 3000, "score_dps": 2900, ...})."""
    await upsert_characters(
        session,
        guild_id,
        [
            CharacterCreate(
                region=region,
                realm_slug="howling-fjord",
                name=name,
                class_name=class_name,
                active_spec=spec,
            )
        ],
    )
    character_id = await session.scalar(select(Character.id).where(Character.name == name))
    assert character_id is not None
    season_id = await get_or_create_season(session, game_version="retail", slug=season)
    await record_scores(
        session, character_id=character_id, season_id=season_id, scores=dict(scores)
    )
    return character_id


async def add_player(
    session: AsyncSession,
    name: str,
    *,
    guild_id: int | None,
    class_name: str,
    spec: str,
    region: str = "eu",
    season: str = SEASON,
    **scores: float,
) -> int:
    """Same, with the scores as keywords: `score_all=3000, score_dps=2900`."""
    return await add_player_with(
        session,
        name,
        guild_id=guild_id,
        class_name=class_name,
        spec=spec,
        scores=scores,
        region=region,
        season=season,
    )


async def set_cutoff(
    session: AsyncSession,
    region: str,
    score: float,
    season: str = SEASON,
    silver: float | None = None,
) -> None:
    season_id = await get_or_create_season(session, game_version="retail", slug=season)
    await upsert_cutoff(
        session,
        season_id=season_id,
        region=region,
        score_p999=score,
        score_p990=score if silver is None else silver,
    )
