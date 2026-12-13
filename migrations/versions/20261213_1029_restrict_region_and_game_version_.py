"""restrict region and game version, normalize realm slug

Revision ID: 33cbc3091622
Revises: ac68ed30fe7c
Create Date: 2026-12-13 10:29:18.478148
"""

from collections.abc import Sequence

from alembic import op

# Revision identifiers (Alembic builds the migration chain from these).
revision: str = "33cbc3091622"
down_revision: str | None = "ac68ed30fe7c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


TABLES = ("guilds", "characters")
ALLOWED = {"game_version": "'retail', 'forever'", "region": "'eu', 'us'"}


def upgrade() -> None:
    # Hand-written: autogenerate does not detect CHECK constraints or triggers.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION normalize_realm_slug() RETURNS trigger AS $$
        BEGIN
            NEW.realm_slug := lower(replace(btrim(NEW.realm_slug), ' ', '-'));
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    for table in TABLES:
        # Fix existing rows. If two rows differ only by realm spelling, the identity index
        # rejects this and the whole migration is rolled back.
        op.execute(
            f"UPDATE {table} SET realm_slug = lower(replace(btrim(realm_slug), ' ', '-')) "
            "WHERE realm_slug <> lower(replace(btrim(realm_slug), ' ', '-'))"
        )
        op.execute(
            f"CREATE TRIGGER trg_{table}_normalize_realm_slug "
            f"BEFORE INSERT OR UPDATE OF realm_slug ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION normalize_realm_slug()"
        )
        # Fails (and rolls everything back) if a stored row has another value.
        for column, allowed in ALLOWED.items():
            op.create_check_constraint(
                op.f(f"ck_{table}_{column}_allowed"), table, f"{column} IN ({allowed})"
            )


def downgrade() -> None:
    for table in TABLES:
        for column in ALLOWED:
            op.drop_constraint(op.f(f"ck_{table}_{column}_allowed"), table, type_="check")
        op.execute(f"DROP TRIGGER trg_{table}_normalize_realm_slug ON {table}")
    op.execute("DROP FUNCTION normalize_realm_slug()")
