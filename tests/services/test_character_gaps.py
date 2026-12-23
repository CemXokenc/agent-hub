"""The gap report: which characters count as never attempted, stale or missing."""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Character
from app.modules.wow.service import CharacterGaps, find_character_gaps

NOW = datetime(2026, 12, 23, tzinfo=UTC)
OLD = NOW - timedelta(days=5)
RECENT = NOW - timedelta(hours=3)


def _character(name: str, **values: Any) -> Character:
    values.setdefault("created_at", OLD)
    return Character(region="eu", realm_slug="silvermoon", name=name, **values)


async def _find(session: AsyncSession, *, examples_limit: int = 20) -> CharacterGaps:
    await session.commit()
    return await find_character_gaps(
        session,
        game_versions=["retail"],
        stale_before=NOW - timedelta(days=2),
        examples_limit=examples_limit,
    )


async def test_sorts_characters_into_the_kinds_of_gap(session: AsyncSession) -> None:
    session.add_all(
        [
            _character("Untouched"),
            _character("Newcomer", created_at=RECENT),
            _character("Fresh", sync_attempted_at=RECENT, last_synced_at=RECENT),
            _character("Outdated", sync_attempted_at=RECENT, last_synced_at=OLD),
            _character("Neverfetched", sync_attempted_at=RECENT),
            _character("Justadded", sync_attempted_at=RECENT, created_at=RECENT),
            _character("Gone", sync_attempted_at=RECENT, missing_since=RECENT),
        ]
    )

    gaps = await _find(session)

    assert [c.name for c in gaps.never_attempted.examples] == ["Untouched"]
    # The one that was never fetched comes first.
    assert [c.name for c in gaps.stale.examples] == ["Neverfetched", "Outdated"]
    assert [c.name for c in gaps.missing.examples] == ["Gone"]


async def test_skips_renamed_and_not_syncable_characters(session: AsyncSession) -> None:
    session.add_all([_character("Old-12345"), _character("Classic", game_version="forever")])

    gaps = await _find(session)

    assert gaps.never_attempted.total == 0


async def test_counts_everything_but_returns_only_the_examples(session: AsyncSession) -> None:
    session.add_all([_character(f"Name{letter}") for letter in "abc"])

    gaps = await _find(session, examples_limit=2)

    assert gaps.never_attempted.total == 3
    assert len(gaps.never_attempted.examples) == 2
