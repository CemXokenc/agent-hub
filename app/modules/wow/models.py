"""Database tables of the WoW module.

Tables are added one at a time, each in its own migration, when the code actually needs them.
Still to come: raid progress, uwf_*.

Identity rule (the same for guilds and characters): a record is uniquely identified by
game version + region + realm + name, where the name is compared CASE-INSENSITIVELY.
It is enforced by the database itself (a unique index on lower(name)), so no code path,
manual or automatic, can create a duplicate.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    DDL,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    event,
    false,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin, allowed_values
from app.modules.wow.constants import (
    BOSS_NAME_MAX_LENGTH,
    CHARACTER_NAME_MAX_LENGTH,
    CLASS_NAME_MAX_LENGTH,
    EXPANSION_MAX_LENGTH,
    FOREVER_RAID_NAME_MAX_LENGTH,
    FOREVER_RAID_TITLE_MAX_LENGTH,
    GAME_VERSION_MAX_LENGTH,
    GUILD_NAME_MAX_LENGTH,
    PERCENT_PRECISION,
    PERCENT_SCALE,
    PROGRESS_MAX_LENGTH,
    RAID_DIFFICULTY_MAX_LENGTH,
    RAID_SLUG_MAX_LENGTH,
    REALM_SLUG_MAX_LENGTH,
    REGION_MAX_LENGTH,
    SCORE_PRECISION,
    SCORE_SCALE,
    SEASON_SLUG_MAX_LENGTH,
    SPEC_NAME_MAX_LENGTH,
    SYNC_KIND_MAX_LENGTH,
    SYNC_STATUS_MAX_LENGTH,
    UWF_REALM_SLUG_MAX_LENGTH,
)
from app.modules.wow.game_versions import DEFAULT_VERSION, GameVersion
from app.modules.wow.raids import RaidDifficulty
from app.modules.wow.regions import Region

# Converts whatever is written to realm_slug into a slug ("Tarren Mill" -> "tarren-mill"), even
# for manual SQL. It is the database twin of utils.normalize_realm_slug.
NORMALIZE_REALM_SLUG_FUNCTION = """
CREATE OR REPLACE FUNCTION normalize_realm_slug() RETURNS trigger AS $$
BEGIN
    NEW.realm_slug := replace(
        translate(lower(btrim(NEW.realm_slug)), chr(39) || chr(8217), ''), ' ', '-'
    );
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""


def _normalize_realm_slug_on_write(table: Table) -> None:
    """Attach the trigger when tables are built from metadata (tests); see also migrations."""
    trigger = f"""
    CREATE TRIGGER trg_{table.name}_normalize_realm_slug
    BEFORE INSERT OR UPDATE OF realm_slug ON {table.name}
    FOR EACH ROW EXECUTE FUNCTION normalize_realm_slug()
    """
    for statement in (NORMALIZE_REALM_SLUG_FUNCTION, trigger):
        event.listen(table, "after_create", DDL(statement))  # type: ignore[no-untyped-call]


class Guild(TimestampMixin, Base):
    __tablename__ = "guilds"
    __table_args__ = (
        allowed_values("game_version", GameVersion),
        allowed_values("region", Region),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    game_version: Mapped[str] = mapped_column(
        String(GAME_VERSION_MAX_LENGTH),
        default=DEFAULT_VERSION.value,
        server_default=DEFAULT_VERSION.value,
    )
    region: Mapped[str] = mapped_column(String(REGION_MAX_LENGTH))  # a Region value
    realm_slug: Mapped[str] = mapped_column(String(REALM_SLUG_MAX_LENGTH))  # "tarren-mill"
    name: Mapped[str] = mapped_column(String(GUILD_NAME_MAX_LENGTH))
    # Replaces the old uaguildlist.txt: only tracked guilds are synced from raider.io.
    # Both `default` (used by Python) and `server_default` (used by the database itself) are
    # set, so the column is correct for rows created by any route.
    is_tracked: Mapped[bool] = mapped_column(default=False, server_default=false())
    # When the members of this guild were last fetched successfully (None = never).
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # WoW Forever only: the guild on Warcraft Logs, and when its reports were last read.
    wcl_guild_id: Mapped[int | None]
    wcl_synced_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# The identity of a guild (see the module docstring). Doubles as the target of every upsert.
Index(
    "uq_guilds_identity",
    Guild.game_version,
    Guild.region,
    Guild.realm_slug,
    func.lower(Guild.name),
    unique=True,
)


class Character(TimestampMixin, Base):
    __tablename__ = "characters"
    __table_args__ = (
        allowed_values("game_version", GameVersion),
        allowed_values("region", Region),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    game_version: Mapped[str] = mapped_column(
        String(GAME_VERSION_MAX_LENGTH),
        default=DEFAULT_VERSION.value,
        server_default=DEFAULT_VERSION.value,
    )
    region: Mapped[str] = mapped_column(String(REGION_MAX_LENGTH))
    realm_slug: Mapped[str] = mapped_column(String(REALM_SLUG_MAX_LENGTH))
    name: Mapped[str] = mapped_column(String(CHARACTER_NAME_MAX_LENGTH))
    # `class` is a reserved word in Python, hence `class_name`.
    # Both fields are nullable: raider.io does not always return them.
    class_name: Mapped[str | None] = mapped_column(String(CLASS_NAME_MAX_LENGTH))
    active_spec: Mapped[str | None] = mapped_column(String(SPEC_NAME_MAX_LENGTH))
    # Foreign key to guilds.id. A character may have no guild (guildless, or added manually).
    # ondelete="SET NULL": if a guild row is deleted, its characters stay and just lose the link.
    # index=True: we filter characters by guild all the time ("members of guild X").
    # Characters are NEVER deleted: leaving a guild only changes this value, and joining another
    # guild updates it in place, so one real character is always exactly one row.
    guild_id: Mapped[int | None] = mapped_column(
        ForeignKey("guilds.id", ondelete="SET NULL"), index=True
    )
    # State of the per-character sync.
    # Last time we tried, successfully or not. This orders the sync queue, so a character that
    # is missing or keeps failing does not block the others.
    sync_attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Last time the profile was actually fetched and stored (None = never).
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when raider.io first answered "no such character", cleared when it is found again.
    missing_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


Index(
    "uq_characters_identity",
    Character.game_version,
    Character.region,
    Character.realm_slug,
    func.lower(Character.name),
    unique=True,
)


# The sync queue: never attempted first, then the longest waiting.
Index("ix_characters_sync_queue", Character.sync_attempted_at.asc().nulls_first(), Character.id)


class Season(Base):
    """A Mythic+ season, registered the first time raider.io mentions it."""

    __tablename__ = "seasons"
    __table_args__ = (
        allowed_values("game_version", GameVersion),
        UniqueConstraint("game_version", "slug"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    game_version: Mapped[str] = mapped_column(String(GAME_VERSION_MAX_LENGTH))
    slug: Mapped[str] = mapped_column(
        String(SEASON_SLUG_MAX_LENGTH)
    )  # raider.io's name, e.g. "season-tww-3"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SeasonCutoff(Base):
    """The lowest overall scores still in the top 0.1% and top 1% of a region in a season.

    Refreshed daily from raider.io; the rankings compare `score_all` with them.
    """

    __tablename__ = "season_cutoffs"
    __table_args__ = (allowed_values("region", Region),)

    season_id: Mapped[int] = mapped_column(
        ForeignKey("seasons.id", ondelete="CASCADE"), primary_key=True
    )
    region: Mapped[str] = mapped_column(String(REGION_MAX_LENGTH), primary_key=True)
    score_p999: Mapped[float] = mapped_column(
        Numeric(SCORE_PRECISION, SCORE_SCALE, asdecimal=False)
    )
    # None until the first refresh after the column was added.
    score_p990: Mapped[float | None] = mapped_column(
        Numeric(SCORE_PRECISION, SCORE_SCALE, asdecimal=False)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


def _score_column() -> Mapped[float]:
    # NUMERIC keeps raider.io's one decimal exact, so "did the score change?" is reliable.
    return mapped_column(
        Numeric(SCORE_PRECISION, SCORE_SCALE, asdecimal=False), default=0, server_default="0"
    )


class ScoreColumns:
    """Mythic+ scores of one character in one season (the old bot's "rio_*" values).

    `spec_0` .. `spec_3` follow raider.io's numbering of the class specializations.
    """

    score_all: Mapped[float] = _score_column()
    score_dps: Mapped[float] = _score_column()
    score_healer: Mapped[float] = _score_column()
    score_tank: Mapped[float] = _score_column()
    score_spec_0: Mapped[float] = _score_column()
    score_spec_1: Mapped[float] = _score_column()
    score_spec_2: Mapped[float] = _score_column()
    score_spec_3: Mapped[float] = _score_column()


class CharacterScore(ScoreColumns, Base):
    """The CURRENT scores: one row per character and season, used for rankings."""

    __tablename__ = "character_scores"

    # RESTRICT: characters are never deleted, and the database protects that.
    character_id: Mapped[int] = mapped_column(
        ForeignKey("characters.id", ondelete="RESTRICT"), primary_key=True
    )
    season_id: Mapped[int] = mapped_column(
        ForeignKey("seasons.id", ondelete="RESTRICT"), primary_key=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


Index("ix_character_scores_ranking", CharacterScore.season_id, CharacterScore.score_all.desc())


class CharacterScoreHistory(ScoreColumns, Base):
    """A snapshot written only when some score differs from the previous one."""

    __tablename__ = "character_score_history"
    __table_args__ = (Index(None, "character_id", "season_id", "recorded_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    character_id: Mapped[int] = mapped_column(ForeignKey("characters.id", ondelete="RESTRICT"))
    season_id: Mapped[int] = mapped_column(ForeignKey("seasons.id", ondelete="RESTRICT"))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


_normalize_realm_slug_on_write(Base.metadata.tables[Guild.__tablename__])
_normalize_realm_slug_on_write(Base.metadata.tables[Character.__tablename__])


class SyncStatus(StrEnum):
    """Possible states of a sync run. Stored as plain text (not a native Postgres enum)."""

    RUNNING = "running"
    SUCCESS = "success"  # every guild synced
    PARTIAL = "partial"  # some guilds failed, the others were saved
    FAILED = "failed"  # aborted, crashed, or nothing succeeded


class SyncRun(Base):
    """One execution of a bulk sync. Replaces the old 400.txt and the failed_guilds set."""

    __tablename__ = "sync_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(
        String(SYNC_KIND_MAX_LENGTH)
    )  # what was synced: "guilds", "characters"
    status: Mapped[str] = mapped_column(String(SYNC_STATUS_MAX_LENGTH))  # a SyncStatus value
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    items_total: Mapped[int] = mapped_column(default=0)
    items_ok: Mapped[int] = mapped_column(default=0)
    items_failed: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None] = mapped_column(Text)  # why the whole run was aborted, if it was
    # One entry per failed item; for guilds: {"guild_id": ..., "guild": ..., "error": ...}.
    details: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)


class GuildRaidProgress(Base):
    """Where a guild stands in a raid: the best difficulty and how many bosses are dead.

    Refreshed by the worker during the raid hours; the commands only read it. A guild with no
    progress in a raid has no row for it.
    """

    __tablename__ = "guild_raid_progress"
    __table_args__ = (
        allowed_values("difficulty", RaidDifficulty),
        CheckConstraint(
            "bosses_killed >= 0 AND bosses_killed <= bosses_total", name="bosses_valid"
        ),
        CheckConstraint("pulls >= 0", name="pulls_valid"),
        CheckConstraint("best_percent >= 0 AND best_percent <= 100", name="best_percent_valid"),
    )

    guild_id: Mapped[int] = mapped_column(
        ForeignKey("guilds.id", ondelete="CASCADE"), primary_key=True
    )
    raid_slug: Mapped[str] = mapped_column(String(RAID_SLUG_MAX_LENGTH), primary_key=True)
    difficulty: Mapped[str] = mapped_column(
        String(RAID_DIFFICULTY_MAX_LENGTH)
    )  # a RaidDifficulty value
    bosses_killed: Mapped[int]
    bosses_total: Mapped[int]
    world_rank: Mapped[int | None]  # None: raider.io has not ranked the guild
    # Pulls and the best boss health left, on the boss being progressed. None: no data / not shown.
    pulls: Mapped[int | None]
    best_percent: Mapped[float | None] = mapped_column(
        Numeric(PERCENT_PRECISION, PERCENT_SCALE, asdecimal=False)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UwfSeason(Base):
    """A raid season of the Ukrainian World First history: expansion, number, final boss.

    Ids grow in the order the seasons are added, which is their chronological order.
    """

    __tablename__ = "uwf_seasons"
    __table_args__ = (allowed_values("game_version", GameVersion),)

    id: Mapped[int] = mapped_column(primary_key=True)
    game_version: Mapped[str] = mapped_column(String(GAME_VERSION_MAX_LENGTH))
    expansion: Mapped[str] = mapped_column(String(EXPANSION_MAX_LENGTH))
    number: Mapped[int]
    boss: Mapped[str] = mapped_column(String(BOSS_NAME_MAX_LENGTH))


Index(
    "uq_uwf_seasons_identity",
    UwfSeason.game_version,
    func.lower(UwfSeason.expansion),
    UwfSeason.number,
    unique=True,
)


class UwfKill(TimestampMixin, Base):
    """One guild's result in one season, entered by hand.

    Guild name and realm are HISTORY (as they were then), so there is no link to `guilds`.
    `renamed_to_*` records that the guild later continued under another name or realm.
    """

    __tablename__ = "uwf_kills"
    __table_args__ = (allowed_values("region", Region),)

    id: Mapped[int] = mapped_column(primary_key=True)
    season_id: Mapped[int] = mapped_column(ForeignKey("uwf_seasons.id", ondelete="RESTRICT"))
    region: Mapped[str] = mapped_column(String(REGION_MAX_LENGTH))
    realm_slug: Mapped[str] = mapped_column(String(UWF_REALM_SLUG_MAX_LENGTH))
    guild_name: Mapped[str] = mapped_column(String(GUILD_NAME_MAX_LENGTH))
    world_rank: Mapped[int]
    pulls: Mapped[int | None]  # None: unknown
    progress: Mapped[str | None] = mapped_column(String(PROGRESS_MAX_LENGTH))  # e.g. "9/9 M"
    renamed_to_name: Mapped[str | None] = mapped_column(String(GUILD_NAME_MAX_LENGTH))
    renamed_to_realm_slug: Mapped[str | None] = mapped_column(String(UWF_REALM_SLUG_MAX_LENGTH))


Index(
    "uq_uwf_kills_identity",
    UwfKill.season_id,
    UwfKill.region,
    UwfKill.realm_slug,
    func.lower(UwfKill.guild_name),
    unique=True,
)
_normalize_realm_slug_on_write(Base.metadata.tables[UwfKill.__tablename__])


class ForeverTier(Base):
    """A tier of WoW Forever raids. Without a raider.io slug it has no world ranks."""

    __tablename__ = "forever_tiers"
    __table_args__ = (CheckConstraint("number > 0", name="number_positive"),)

    number: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    raiderio_slug: Mapped[str | None] = mapped_column(String(RAID_SLUG_MAX_LENGTH), unique=True)


class ForeverRaid(Base):
    """A raid of WoW Forever: one column of the progress table. Filled from Warcraft Logs."""

    __tablename__ = "forever_raids"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(FOREVER_RAID_NAME_MAX_LENGTH), unique=True)
    short_name: Mapped[str] = mapped_column(String(FOREVER_RAID_TITLE_MAX_LENGTH))
    position: Mapped[int]  # column order; may be edited by hand
    # None: not assigned yet, the raid is not shown and does not count for the cup.
    tier: Mapped[int | None] = mapped_column(ForeignKey("forever_tiers.number"))


class ForeverBoss(Base):
    __tablename__ = "forever_bosses"
    __table_args__ = (UniqueConstraint("raid_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    raid_id: Mapped[int] = mapped_column(ForeignKey("forever_raids.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(BOSS_NAME_MAX_LENGTH))


class ForeverBossWclId(Base):
    """Warcraft Logs has several encounter ids for one boss."""

    __tablename__ = "forever_boss_wcl_ids"

    wcl_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    boss_id: Mapped[int] = mapped_column(ForeignKey("forever_bosses.id", ondelete="CASCADE"))


class ForeverPull(Base):
    """One boss pull seen in Warcraft Logs, stored once however many players logged it."""

    __tablename__ = "forever_pulls"
    __table_args__ = (
        UniqueConstraint("guild_id", "boss_id", "started_at"),
        CheckConstraint("boss_percent >= 0 AND boss_percent <= 100", name="boss_percent_valid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    guild_id: Mapped[int] = mapped_column(ForeignKey("guilds.id", ondelete="CASCADE"))
    boss_id: Mapped[int] = mapped_column(ForeignKey("forever_bosses.id", ondelete="CASCADE"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    is_kill: Mapped[bool]
    boss_percent: Mapped[float | None] = mapped_column(
        Numeric(PERCENT_PRECISION, PERCENT_SCALE, asdecimal=False)
    )


class GuildBossProgress(Base):
    """What raider.io says about one boss of a guild; it wins over the pulls of the logs."""

    __tablename__ = "guild_boss_progress"
    __table_args__ = (
        CheckConstraint("pulls >= 0", name="pulls_valid"),
        CheckConstraint("best_percent >= 0 AND best_percent <= 100", name="best_percent_valid"),
    )

    guild_id: Mapped[int] = mapped_column(
        ForeignKey("guilds.id", ondelete="CASCADE"), primary_key=True
    )
    boss_id: Mapped[int] = mapped_column(
        ForeignKey("forever_bosses.id", ondelete="CASCADE"), primary_key=True
    )
    killed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pulls: Mapped[int | None]
    best_percent: Mapped[float | None] = mapped_column(
        Numeric(PERCENT_PRECISION, PERCENT_SCALE, asdecimal=False)
    )


class ForeverRank(Base):
    """World rank of a guild, by raider.io raid slug. None: not ranked."""

    __tablename__ = "forever_ranks"

    guild_id: Mapped[int] = mapped_column(
        ForeignKey("guilds.id", ondelete="CASCADE"), primary_key=True
    )
    raiderio_slug: Mapped[str] = mapped_column(String(RAID_SLUG_MAX_LENGTH), primary_key=True)
    world_rank: Mapped[int | None]
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
