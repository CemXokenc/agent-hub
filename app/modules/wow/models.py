"""Database tables of the WoW module.

Tables are added one at a time, each in its own migration, when the code actually needs them.
Still to come: score history, raid progress, uwf_*.
"""

from sqlalchemy import ForeignKey, String, UniqueConstraint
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
