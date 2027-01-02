"""Rankings of characters by Mythic+ score: the general ranking and the tournament lists.

Service layer: reads the database, never commits. Both features share one query
(`_ranked`), they differ only in the filters and in the score column that is sorted by.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import (
    ColumnElement,
    Float,
    Select,
    SQLColumnExpression,
    and_,
    case,
    false,
    func,
    or_,
    select,
    tuple_,
    type_coerce,
)
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.constants import (
    CATEGORY_MELEE,
    CATEGORY_RANGED,
    SCORE_SCALE,
    TOURNAMENT_MIN_SCORE,
)
from app.modules.wow.models import (
    Character,
    CharacterScore,
    CharacterScoreHistory,
    Guild,
    Season,
    SeasonCutoff,
)
from app.modules.wow.name_search import matching_names
from app.modules.wow.rank_filters import RankFilterError, parse_rank_filter
from app.modules.wow.regions import Region
from app.modules.wow.service import NOT_RENAMED, get_current_season, get_season
from app.modules.wow.specs import Role, UnknownSpecError, dps_spec_keys
from app.modules.wow.utils import normalize_realm_slug
from app.modules.wow.weeks import week_start


class UnknownSeasonError(Exception):
    """The season is not known (no character has scores in it)."""


@dataclass(frozen=True)
class RankedCharacter:
    character_id: int
    name: str
    region: str
    realm_slug: str
    class_name: str | None
    active_spec: str | None
    guild_name: str | None
    score: float  # the score the list is sorted by
    score_all: float  # the overall score (what the top 0.1% marker is about)
    in_top_cutoff: bool
    in_silver_cutoff: bool
    # How much `score` grew since the weekly reset; None: unknown or not asked for.
    weekly_gain: float | None = None


@dataclass(frozen=True)
class Ranking:
    season: str | None  # None: there are no scores at all yet
    total: int  # how many characters match, on all pages
    entries: list[RankedCharacter]
    cutoffs: dict[str, float]  # region -> the lowest overall score of the top 0.1%
    silver_cutoffs: dict[str, float]  # the same for the top 1%


class TournamentFormat(StrEnum):
    THREE_ROLES = "three_roles"  # tank / healer / DPS
    FOUR_ROLES = "four_roles"  # tank / healer / melee DPS / ranged DPS


TOURNAMENT_CATEGORIES: dict[TournamentFormat, tuple[str, ...]] = {
    TournamentFormat.THREE_ROLES: (Role.TANK.value, Role.HEALER.value, Role.DPS.value),
    TournamentFormat.FOUR_ROLES: (
        Role.TANK.value,
        Role.HEALER.value,
        CATEGORY_MELEE,
        CATEGORY_RANGED,
    ),
}


@dataclass(frozen=True)
class TournamentCategory:
    key: str
    entries: list[RankedCharacter]


@dataclass(frozen=True)
class Tournament:
    season: str | None
    guild_name: str
    categories: list[TournamentCategory]


def _score_of(
    model: type[CharacterScore] | type[CharacterScoreHistory],
    columns: dict[str | None, tuple[str, ...]],
) -> SQLColumnExpression[float]:
    """The score a character is ranked by, from the columns of `RankFilter.score_columns()`.

    It is built for the current scores and for the history alike, so that the weekly gain
    compares like with like. A single column stays a plain column (the index can serve it).
    With per-class columns the statement must join Character.
    """

    def best(names: tuple[str, ...]) -> SQLColumnExpression[float]:
        chosen = [getattr(model, name) for name in names]
        return chosen[0] if len(chosen) == 1 else func.greatest(*chosen)

    if not columns:  # nobody matches; any column will do
        return model.score_all
    if len(set(columns.values())) == 1:
        return best(next(iter(columns.values())))
    return case(
        *[
            (func.lower(Character.class_name) == class_name.casefold(), best(names))
            for class_name, names in columns.items()
            if class_name is not None
        ]
    )


async def _ranked_names(
    session: AsyncSession, season: Season, conditions: Sequence[ColumnElement[bool]]
) -> list[str]:
    """The names (lower case) of everybody who has a score in the season.

    `conditions` narrow them (they may use Character only).
    """
    statement = (
        select(func.lower(Character.name))
        .distinct()
        .select_from(CharacterScore)
        .join(Character, Character.id == CharacterScore.character_id)
        .where(
            CharacterScore.season_id == season.id,
            Character.game_version == season.game_version,
            Character.missing_since.is_(None),
            NOT_RENAMED,
            *conditions,
        )
    )
    return list(await session.scalars(statement))


def _best_of_every_class(
    season: Season,
    score: SQLColumnExpression[float],
    conditions: Sequence[ColumnElement[bool]],
) -> Select[int]:
    """The id of the best character of every class, among the ones _ranked() would list."""
    class_key = func.lower(Character.class_name)
    return (
        select(Character.id)
        .select_from(CharacterScore)
        .join(Character, Character.id == CharacterScore.character_id)
        .outerjoin(Guild, Guild.id == Character.guild_id)
        .where(
            CharacterScore.season_id == season.id,
            Character.game_version == season.game_version,
            Character.missing_since.is_(None),
            NOT_RENAMED,
            Character.class_name.is_not(None),
            score > 0,
            *conditions,
        )
        .ext(distinct_on(class_key))  # DISTINCT ON keeps the first row of each class
        .order_by(class_key, score.desc(), Character.id)
        .correlate(None)  # its own FROM, not the tables of the query around it
    )


async def _ranked(
    session: AsyncSession,
    *,
    season: Season,
    score: SQLColumnExpression[float],
    min_score: float,
    conditions: Sequence[ColumnElement[bool]],
    limit: int,
    offset: int = 0,
) -> tuple[int, list[RankedCharacter]]:
    """Characters with a score above zero, best first.

    Returns (matching total, the `limit` characters that follow the first `offset`).
    """
    statement = (
        select(
            Character.id.label("character_id"),
            Character.name,
            Character.region,
            Character.realm_slug,
            Character.class_name,
            Character.active_spec,
            Guild.name.label("guild_name"),
            type_coerce(score, Float).label("score"),
            CharacterScore.score_all,
            func.coalesce(CharacterScore.score_all >= SeasonCutoff.score_p999, False).label(
                "in_top_cutoff"
            ),
            func.coalesce(CharacterScore.score_all >= SeasonCutoff.score_p990, False).label(
                "in_silver_cutoff"
            ),
            func.count().over().label("total"),
        )
        .select_from(CharacterScore)
        .join(Character, Character.id == CharacterScore.character_id)
        .outerjoin(Guild, Guild.id == Character.guild_id)
        .outerjoin(
            SeasonCutoff,
            and_(
                SeasonCutoff.season_id == CharacterScore.season_id,
                SeasonCutoff.region == Character.region,
            ),
        )
        .where(
            CharacterScore.season_id == season.id,
            Character.game_version == season.game_version,
            # raider.io no longer knows these: their scores are stale.
            Character.missing_since.is_(None),
            NOT_RENAMED,
            score > 0,
            score >= min_score,
            *conditions,
        )
        .order_by(score.desc(), Character.id)
        .limit(limit)
        .offset(offset)
    )
    rows = (await session.execute(statement)).all()
    entries = [
        RankedCharacter(
            character_id=row.character_id,
            name=row.name,
            region=row.region,
            realm_slug=row.realm_slug,
            class_name=row.class_name,
            active_spec=row.active_spec,
            guild_name=row.guild_name,
            score=row.score,
            score_all=row.score_all,
            in_top_cutoff=row.in_top_cutoff,
            in_silver_cutoff=row.in_silver_cutoff,
        )
        for row in rows
    ]
    if rows:
        return rows[0].total, entries
    if offset == 0:
        return 0, entries
    # A page beyond the end has no row to carry the window count: count on its own.
    everything = statement.limit(None).offset(None).order_by(None).subquery()
    total = await session.scalar(select(func.count()).select_from(everything))
    return total or 0, entries


async def _with_weekly_gain(
    session: AsyncSession,
    *,
    season: Season,
    columns: dict[str | None, tuple[str, ...]],
    entries: list[RankedCharacter],
    now: datetime,
) -> list[RankedCharacter]:
    """The entries with the growth of the sorted score since the reset of their region.

    The starting point is the last history snapshot before the reset. History gets a row only
    when a score changes, so an old snapshot is still the value the week started with. A
    character without such a snapshot keeps `weekly_gain=None`.
    """
    column = _score_of(CharacterScoreHistory, columns)
    baselines: dict[int, float] = {}
    for region in {entry.region for entry in entries}:
        statement = (
            select(CharacterScoreHistory.character_id, column)
            .join(Character, Character.id == CharacterScoreHistory.character_id)
            # DISTINCT ON keeps the first row of each character: the newest, by the ordering.
            .ext(distinct_on(CharacterScoreHistory.character_id))
            .where(
                CharacterScoreHistory.season_id == season.id,
                CharacterScoreHistory.character_id.in_(
                    [entry.character_id for entry in entries if entry.region == region]
                ),
                CharacterScoreHistory.recorded_at < week_start(Region(region), now),
            )
            .order_by(
                CharacterScoreHistory.character_id,
                CharacterScoreHistory.recorded_at.desc(),
                CharacterScoreHistory.id.desc(),
            )
        )
        for character_id, value in await session.execute(statement):
            baselines[character_id] = value
    return [
        replace(entry, weekly_gain=round(entry.score - baselines[entry.character_id], SCORE_SCALE))
        if entry.character_id in baselines
        else entry
        for entry in entries
    ]


async def _find_season(session: AsyncSession, game_version: str, slug: str | None) -> Season | None:
    if slug is None:
        return await get_current_season(session, game_version=game_version)
    season = await get_season(session, game_version=game_version, slug=slug)
    if season is None:
        raise UnknownSeasonError(f"Unknown season {slug!r}")
    return season


async def rank_characters(
    session: AsyncSession,
    *,
    game_version: str,
    season: str | None = None,
    guild_names: Sequence[str] = (),
    include_guildless: bool = False,
    class_names: Sequence[str] = (),
    specs: Sequence[str] = (),
    roles: Sequence[str] = (),
    names: Sequence[str] = (),
    best_per_class: bool = False,
    realms: Sequence[str] = (),
    limit: int,
    offset: int = 0,
    now: datetime | None = None,
) -> Ranking:
    """One page of the best characters of a season.

    The class, spec and role filters are described in rank_filters.py. A character is sorted by
    the best of the scores that match them (the overall score when no spec or role is chosen).
    No guild names and no `include_guildless` = everyone. `weekly_gain` is about the score that
    is sorted by. `names` keeps only the characters called so; see name_search.matching_names().
    `best_per_class` keeps the best matching character of every class. `realms` (names or slugs)
    keeps the characters of these realms, in any region.
    """
    wanted_filter = parse_rank_filter(class_names, specs, roles)
    columns = wanted_filter.score_columns()
    score = _score_of(CharacterScore, columns)

    conditions: list[ColumnElement[bool]] = []
    if wanted_filter.class_names:
        # Only the classes that can match: a role may rule some of the chosen ones out.
        matching = [name.casefold() for name in columns if name is not None]
        conditions.append(func.lower(Character.class_name).in_(matching) if matching else false())

    if guild_names or include_guildless:
        wanted = [func.lower(Guild.name).in_([name.casefold() for name in guild_names])]
        if include_guildless:
            wanted.append(Character.guild_id.is_(None))
        conditions.append(or_(*wanted))

    realm_conditions: list[ColumnElement[bool]] = []
    if realms:
        slugs = [normalize_realm_slug(realm) for realm in realms]
        realm_conditions.append(Character.realm_slug.in_(slugs))
        conditions += realm_conditions

    found = await _find_season(session, game_version, season)
    if found is None:
        return Ranking(season=None, total=0, entries=[], cutoffs={}, silver_cutoffs={})
    if names:
        known = await _ranked_names(session, found, realm_conditions)
        # Comparing with every name takes a while: not on the event loop.
        matched = await asyncio.to_thread(matching_names, names, known)
        conditions.append(func.lower(Character.name).in_(matched))
    if best_per_class:
        conditions.append(Character.id.in_(_best_of_every_class(found, score, conditions)))
    total, entries = await _ranked(
        session,
        season=found,
        score=score,
        min_score=0,  # everybody with a score
        conditions=conditions,
        limit=limit,
        offset=offset,
    )
    entries = await _with_weekly_gain(
        session,
        season=found,
        columns=columns,
        entries=entries,
        now=now or datetime.now(UTC),
    )
    rows = (
        await session.execute(
            select(SeasonCutoff.region, SeasonCutoff.score_p999, SeasonCutoff.score_p990).where(
                SeasonCutoff.season_id == found.id
            )
        )
    ).all()
    return Ranking(
        season=found.slug,
        total=total,
        entries=entries,
        cutoffs={row.region: row.score_p999 for row in rows},
        silver_cutoffs={row.region: row.score_p990 for row in rows if row.score_p990 is not None},
    )


async def tournament(
    session: AsyncSession,
    *,
    guild: Guild,
    tournament_format: TournamentFormat,
    top: int,
    season: str | None = None,
) -> Tournament:
    """The best players of one guild in every category of the format.

    A character may appear in several lists (a tank and a healer score are separate). Melee and
    ranged DPS are told apart by the (class, spec) the character plays now, see specs.py.
    """
    found = await _find_season(session, guild.game_version, season)
    if found is None:
        return Tournament(season=None, guild_name=guild.name, categories=[])
    of_guild = Character.guild_id == guild.id
    categories = []
    for key in TOURNAMENT_CATEGORIES[tournament_format]:
        conditions = [of_guild]
        match key:
            case Role.TANK.value:
                score = CharacterScore.score_tank
            case Role.HEALER.value:
                score = CharacterScore.score_healer
            case Role.DPS.value:
                score = CharacterScore.score_dps
            case _:
                score = CharacterScore.score_dps
                conditions.append(
                    tuple_(func.lower(Character.class_name), func.lower(Character.active_spec)).in_(
                        dps_spec_keys(ranged=key == CATEGORY_RANGED)
                    )
                )
        _, entries = await _ranked(
            session,
            season=found,
            score=score,
            min_score=TOURNAMENT_MIN_SCORE,
            conditions=conditions,
            limit=top,
        )
        categories.append(TournamentCategory(key=key, entries=entries))
    return Tournament(season=found.slug, guild_name=guild.name, categories=categories)


__all__ = [
    "RankFilterError",
    "Ranking",
    "TournamentFormat",
    "UnknownSeasonError",
    "UnknownSpecError",
    "rank_characters",
    "tournament",
]
