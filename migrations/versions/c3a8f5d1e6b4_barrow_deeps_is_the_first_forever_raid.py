"""Barrow Deeps is the first Forever raid

Data only: `position` is the order of the columns and of the ranking.

Revision ID: c3a8f5d1e6b4
Revises: b7e1c4a9d2f3
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c3a8f5d1e6b4"
down_revision: str | None = "b7e1c4a9d2f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _place(first: str, second: str) -> None:
    op.execute(
        f"UPDATE forever_raids SET position = CASE name WHEN '{first}' THEN 1 ELSE 2 END "
        f"WHERE name IN ('{first}', '{second}')"
    )


def upgrade() -> None:
    _place("Barrow Deeps", "Hyjal Summit")


def downgrade() -> None:
    _place("Hyjal Summit", "Barrow Deeps")
