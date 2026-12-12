"""Database tables of the WoW module.

Tables are added one at a time, each in its own migration, when the code actually needs them.
Still to come: score history, raid progress, uwf_*.

Identity rule (the same for guilds and characters): a record is uniquely identified by
game version + region + realm + name, where the name is compared CASE-INSENSITIVELY.
It is enforced by the database itself (a unique index on lower(name)), so no code path,
manual or automatic, can create a duplicate.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, false, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin
from app.modules.wow.game_versions import DEFAULT_VERSION


class Guild(TimestampMixin, Base):
    __tablename__ = "guilds"

    id: Mapped[int] = mapped_column(primary_key=True)
    game_version: Mapped[str] = mapped_column(
        String(16), default=DEFAULT_VERSION.value, server_default=DEFAULT_VERSION.value
    )
    region: Mapped[str] = mapped_column(String(8))  # "eu", "us", ...
    realm_slug: Mapped[str] = mapped_column(String(100))  # "tarren-mill"
    name: Mapped[str] = mapped_column(String(100))
    # Replaces the old uaguildlist.txt: only tracked guilds are synced from raider.io.
    # Both `default` (used by Python) and `server_default` (used by the database itself) are
    # set, so the column is correct for rows created by any route.
    is_tracked: Mapped[bool] = mapped_column(default=False, server_default=false())
    # When the members of this guild were last fetched successfully (None = never).
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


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

    id: Mapped[int] = mapped_column(primary_key=True)
    game_version: Mapped[str] = mapped_column(
        String(16), default=DEFAULT_VERSION.value, server_default=DEFAULT_VERSION.value
    )
    region: Mapped[str] = mapped_column(String(8))
    realm_slug: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(50))
    # `class` is a reserved word in Python, hence `class_name`.
    # Both fields are nullable: raider.io does not always return them.
    class_name: Mapped[str | None] = mapped_column(String(50))
    active_spec: Mapped[str | None] = mapped_column(String(50))
    # Foreign key to guilds.id. A character may have no guild (guildless, or added manually).
    # ondelete="SET NULL": if a guild row is deleted, its characters stay and just lose the link.
    # index=True: we filter characters by guild all the time ("members of guild X").
    # Characters are NEVER deleted: leaving a guild only changes this value, and joining another
    # guild updates it in place, so one real character is always exactly one row.
    guild_id: Mapped[int | None] = mapped_column(
        ForeignKey("guilds.id", ondelete="SET NULL"), index=True
    )
    # TODO (later): the guild_id of a character who left the guild goes stale until the
    # per-character sync (which reads the character's current guild) is added.


Index(
    "uq_characters_identity",
    Character.game_version,
    Character.region,
    Character.realm_slug,
    func.lower(Character.name),
    unique=True,
)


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
    kind: Mapped[str] = mapped_column(String(32))  # what was synced, e.g. "guilds"
    status: Mapped[str] = mapped_column(String(16))  # a SyncStatus value
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    guilds_total: Mapped[int] = mapped_column(default=0)
    guilds_ok: Mapped[int] = mapped_column(default=0)
    guilds_failed: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None] = mapped_column(Text)  # why the whole run was aborted, if it was
    # One entry per failed guild: {"guild_id": ..., "guild": "eu/realm/name", "error": "..."}.
    details: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
