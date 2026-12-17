"""drop apostrophes from realm slugs

Revision ID: 2654f9f36ce6
Revises: 02ddad765f7e
Create Date: 2026-12-17 06:54:54.608792
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# Revision identifiers (Alembic builds the migration chain from these).
revision: str = "2654f9f36ce6"
down_revision: str | None = "02ddad765f7e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Frozen copies: a migration must not change when the application code does.
# The characters are ' and the typographic apostrophe (chr(8217)).
_STRIPPED = "translate({column}, chr(39) || chr(8217), '')"

_FUNCTION = """
CREATE OR REPLACE FUNCTION normalize_realm_slug() RETURNS trigger AS $$
BEGIN
    NEW.realm_slug := {expression};
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

# table -> (the other columns of its unique identity, the name column)
_IDENTITIES = {
    "guilds": ("game_version, region", "name"),
    "characters": ("game_version, region", "name"),
    "uwf_kills": ("season_id, region", "guild_name"),
}


def _check_collisions() -> None:
    """Fail before changing anything if two rows would become the same record."""
    found = []
    for table, (scope, name) in _IDENTITIES.items():
        slug = _STRIPPED.format(column="realm_slug")
        rows = op.get_bind().execute(
            sa.text(
                f"SELECT string_agg(id::text, ', ' ORDER BY id) FROM {table} "
                f"GROUP BY {scope}, {slug}, lower({name}) HAVING count(*) > 1"
            )
        )
        found += [f"{table}: ids {ids}" for ids in rows.scalars()]
    if found:
        raise RuntimeError(
            "Rows would collide without apostrophes, resolve them first: " + "; ".join(found)
        )


def upgrade() -> None:
    _check_collisions()
    stripped_new = _STRIPPED.format(column="lower(btrim(NEW.realm_slug))")
    expression = f"replace({stripped_new}, ' ', '-')"
    op.execute(_FUNCTION.format(expression=expression))
    columns = [(table, "realm_slug") for table in _IDENTITIES]
    columns.append(("uwf_kills", "renamed_to_realm_slug"))  # has no trigger
    for table, column in columns:
        stripped = _STRIPPED.format(column=column)
        op.execute(f"UPDATE {table} SET {column} = {stripped} WHERE {column} <> {stripped}")


def downgrade() -> None:
    # Only the function: the removed apostrophes cannot be restored.
    op.execute(_FUNCTION.format(expression="lower(replace(btrim(NEW.realm_slug), ' ', '-'))"))
