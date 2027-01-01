"""clear Forever kill times taken from the wrong raider.io field

Data only: `pullEndedAt` of raid-progress is the end of the first pull, not the kill. The next
`scripts.sync_forever` fills the times again. Pull counts stay.

Revision ID: b7e1c4a9d2f3
Revises: 942d48c047e9
"""

from collections.abc import Sequence

from alembic import op

revision: str = "b7e1c4a9d2f3"
down_revision: str | None = "942d48c047e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE guild_boss_progress SET killed_at = NULL")


def downgrade() -> None:
    """The removed times were wrong: nothing to restore."""
