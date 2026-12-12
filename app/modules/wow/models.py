"""Database tables of the WoW module.

Only one table for now. The rest (characters, score history, uwf_*) will be added one
at a time, each in its own migration, when the code actually needs it.
"""

from sqlalchemy import String, UniqueConstraint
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
