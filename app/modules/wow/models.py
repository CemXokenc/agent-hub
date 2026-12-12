"""Database tables of the WoW module.

Tables are added one at a time, each in its own migration, when the code actually needs them.
Still to come: score history, raid progress, uwf_*.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, false, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin


class Guild(TimestampMixin, Base):
    __tablename__ = "guilds"
    __table_args__ = (
        # A guild is uniquely identified by region + realm + name.
        # The upsert in service.py relies on exactly this set of columns.
        UniqueConstraint("region", "realm_slug", "name", name="uq_guilds_region_realm_slug_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    region: Mapped[str] = mapped_column(String(8))  # "eu", "us", ...
    realm_slug: Mapped[str] = mapped_column(String(100))  # "tarren-mill"
    name: Mapped[str] = mapped_column(String(100))
    # Replaces the old uaguildlist.txt: only tracked guilds are synced from raider.io.
    # Both `default` (used by Python) and `server_default` (used by the database itself) are
    # set, so the column is correct for rows created by any route.
    is_tracked: Mapped[bool] = mapped_column(default=False, server_default=false())
    # When the members of this guild were last fetched successfully (None = never).
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # TODO (later): case-insensitive uniqueness of the name (unique index on lower(name)).


class Character(TimestampMixin, Base):
    __tablename__ = "characters"
    __table_args__ = (
        UniqueConstraint(
            "region", "realm_slug", "name", name="uq_characters_region_realm_slug_name"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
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
    guild_id: Mapped[int | None] = mapped_column(
        ForeignKey("guilds.id", ondelete="SET NULL"), index=True
    )
    # TODO (later): the guild_id of a character who left the guild goes stale until we add
    # membership history (a guild_memberships table).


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
