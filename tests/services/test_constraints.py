"""Value rules enforced by the database itself, whatever code (or person) writes the row."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Character, Guild


@pytest.mark.parametrize("model", [Guild, Character])
@pytest.mark.parametrize(
    ("column", "value"),
    [("region", "kr"), ("region", "EU"), ("game_version", "classic"), ("game_version", "Retail")],
)
async def test_database_rejects_values_outside_the_allowed_set(
    session: AsyncSession, model: type[Guild] | type[Character], column: str, value: str
) -> None:
    values = {"region": "eu", "realm_slug": "x", "name": "Grim", column: value}
    session.add(model(**values))

    with pytest.raises(IntegrityError):
        await session.commit()


@pytest.mark.parametrize("table", ["guilds", "characters"])
async def test_database_turns_the_realm_into_a_slug(session: AsyncSession, table: str) -> None:
    await session.execute(
        text(
            f"INSERT INTO {table} (region, realm_slug, name) VALUES ('eu', ' Tarren Mill ', 'Grim')"
        )
    )
    inserted = await session.scalar(text(f"SELECT realm_slug FROM {table}"))
    await session.execute(text(f"UPDATE {table} SET realm_slug = 'Twisting Nether'"))
    updated = await session.scalar(text(f"SELECT realm_slug FROM {table}"))

    assert (inserted, updated) == ("tarren-mill", "twisting-nether")
