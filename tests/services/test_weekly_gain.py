"""Weekly score gain of the ranking: history snapshots around the reset of the region."""

from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow import ranking
from app.modules.wow.models import CharacterScoreHistory
from app.modules.wow.service import get_or_create_season, record_scores
from tests.ranking_data import SEASON, add_player

NOW = datetime(2026, 12, 23, 12, tzinfo=UTC)  # Wednesday, after both resets
BEFORE = datetime(2026, 12, 10, tzinfo=UTC)
# After the US reset (Tuesday 15:00), before the EU one (Wednesday 04:00).
BETWEEN_RESETS = datetime(2026, 12, 22, 20, tzinfo=UTC)


async def backdate(session: AsyncSession, character_id: int, moment: datetime) -> None:
    """Move the newest snapshot (dated by the database clock) to the given moment."""
    newest = select(func.max(CharacterScoreHistory.id)).where(
        CharacterScoreHistory.character_id == character_id
    )
    await session.execute(
        update(CharacterScoreHistory)
        .where(CharacterScoreHistory.id == newest.scalar_subquery())
        .values(recorded_at=moment)
    )


async def add_mage(
    session: AsyncSession,
    name: str,
    *snapshots: tuple[datetime, float],
    region: str = "eu",
) -> None:
    """A mage whose overall and DPS scores changed at the given moments."""
    moment, score = snapshots[0]
    character_id = await add_player(
        session, name, guild_id=None, class_name="Mage", spec="Frost", region=region,
        score_all=score, score_dps=score / 2,
    )  # fmt: skip
    await backdate(session, character_id, moment)
    season_id = await get_or_create_season(session, game_version="retail", slug=SEASON)
    for moment, score in snapshots[1:]:
        await record_scores(
            session,
            character_id=character_id,
            season_id=season_id,
            scores={"score_all": score, "score_dps": score / 2},
        )
        await backdate(session, character_id, moment)


async def gains(session: AsyncSession, role: str = "all") -> dict[str, float | None]:
    result = await ranking.rank_characters(
        session, game_version="retail", roles=[role], limit=10, now=NOW
    )
    return {entry.name: entry.weekly_gain for entry in result.entries}


async def test_the_gain_counts_from_the_last_snapshot_before_the_reset(
    session: AsyncSession,
) -> None:
    this_week = datetime(2026, 12, 23, 8, tzinfo=UTC)
    await add_mage(
        session, "Grows",
        (BEFORE, 2000), (BETWEEN_RESETS, 2100.3), (this_week, 2154.5),
    )  # fmt: skip
    await add_mage(session, "Idle", (BEFORE, 1900))
    await add_mage(session, "New", (this_week, 1800))

    # Tuesday evening is before the EU reset, so it is the starting point.
    assert await gains(session) == {"Grows": 54.2, "Idle": 0.0, "New": None}


async def test_each_region_has_its_own_reset(session: AsyncSession) -> None:
    await add_mage(session, "Eu", (BEFORE, 2000), (BETWEEN_RESETS, 2100))
    await add_mage(session, "Us", (BEFORE, 2000), (BETWEEN_RESETS, 2100), region="us")

    # The same change belongs to the finished week in the EU and to the new one in the US.
    assert await gains(session) == {"Eu": 0.0, "Us": 100.0}


async def test_the_gain_is_about_the_sorted_score(session: AsyncSession) -> None:
    await add_mage(session, "Grows", (BEFORE, 2000), (NOW, 2100))

    assert await gains(session, role="dps") == {"Grows": 50.0}


async def test_the_gain_of_several_filters_compares_the_best_scores(session: AsyncSession) -> None:
    await add_mage(session, "Grows", (BEFORE, 1000), (NOW, 1100))

    result = await ranking.rank_characters(
        session,
        game_version="retail",
        class_names=["Mage", "Warrior"],
        roles=["tank", "dps"],
        limit=10,
        now=NOW,
    )

    # score_dps is half of the overall score in add_mage
    assert [(e.score, e.weekly_gain) for e in result.entries] == [(550.0, 50.0)]
