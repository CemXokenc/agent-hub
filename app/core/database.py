"""Database connection: engine, sessions and the declarative base class."""

from collections.abc import AsyncIterator
from datetime import datetime
from enum import StrEnum
from typing import Annotated

from fastapi import Depends
from sqlalchemy import CheckConstraint, DateTime, MetaData, func
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.config import settings

# Naming convention for constraints and indexes. Without it Postgres invents names itself,
# and Alembic cannot reliably drop or alter those constraints in future migrations.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Every model (table) inherits from this class."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class TimestampMixin:
    """Adds `created_at` and `updated_at` columns to a table.

    The timestamps are set by the database itself (server_default), so they are correct
    even for rows inserted outside of our application code.
    """

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


def allowed_values(column: str, values: type[StrEnum]) -> CheckConstraint:
    """CHECK (column IN (...)), named ck_<table>_<column>_allowed."""
    allowed = ", ".join(f"'{member.value}'" for member in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=f"{column}_allowed")


# The engine is created once per application and manages the connection pool.
# pool_pre_ping checks a connection before using it (useful after a database restart).
engine = create_async_engine(settings.database_url, pool_pre_ping=True)

# Session factory. expire_on_commit=False is required with async: otherwise objects expire
# after commit and any attribute access would silently try to hit the database.
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: yields one session per HTTP request and closes it afterwards.

    The session does NOT commit on its own. Whoever modifies data is responsible for commit.
    """
    async with SessionLocal() as session:
        yield session


# Shorthand so routers can write `db: DbSession` instead of `db: AsyncSession = Depends(get_db)`.
DbSession = Annotated[AsyncSession, Depends(get_db)]
