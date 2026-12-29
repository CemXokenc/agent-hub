"""The weekly audit: the week, the turns it takes and the Markdown it writes."""

import time
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.assistant import service
from app.modules.assistant.constants import AnswerKind, Channel, FailureReason, MessageRole
from app.modules.assistant.models import Message
from app.modules.assistant.report import Week, previous_week, render_report, week_of, write_report
from app.modules.auth.models import User

WEEK = Week(date(2026, 12, 21))


@pytest.fixture
def kyiv_time(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    if not hasattr(time, "tzset"):
        pytest.skip("the local time zone cannot be changed on Windows")
    monkeypatch.setenv("TZ", "Europe/Kyiv")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_a_week_starts_on_monday() -> None:
    assert week_of(date(2026, 12, 27)) == WEEK  # Sunday
    assert previous_week(date(2026, 12, 28)) == WEEK  # the Monday of the job
    assert WEEK.last == date(2026, 12, 27)


@pytest.mark.usefixtures("kyiv_time")
def test_a_week_with_a_clock_change_is_one_hour_shorter() -> None:
    start, end = Week(date(2027, 3, 22)).bounds()

    assert (start.hour, end.hour) == (0, 0)
    assert end.timestamp() - start.timestamp() == timedelta(days=7, hours=-1).total_seconds()


async def _ask(session: AsyncSession, conversation_id: int, text: str, asked_at: datetime) -> int:
    message_id = await service.add_message(session, conversation_id, MessageRole.USER, text)
    await session.execute(
        update(Message).where(Message.id == message_id).values(created_at=asked_at)
    )
    return message_id


async def _conversation(session: AsyncSession) -> int:
    user = User(name="friend")
    session.add(user)
    await session.flush()
    return await service.create_conversation(session, user.id, Channel.WEB)


async def test_the_report_holds_the_turns_of_its_week_only(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    start, end = WEEK.bounds()
    conversation = await _conversation(session)
    second = timedelta(seconds=1)
    await _ask(session, conversation, "too early", start - second)
    await _ask(session, conversation, "show the top", start)
    await service.add_message(
        session,
        conversation,
        MessageRole.ASSISTANT,
        "call",
        tool_name="wow_rank",
        tool_args={"limit": 10, "name": None},
        model="m",
        tokens=40,
        kind=AnswerKind.TOOL,
    )
    failed = await _ask(session, conversation, "# not a header\nsecond line", end - second)
    await service.mark_failed(session, failed, FailureReason.MODEL)
    await _ask(session, conversation, "too late", end)
    await session.commit()

    path = await write_report(session_factory, tmp_path / "reports", WEEK)
    text = path.read_text(encoding="utf-8")

    assert path.name == "2026-12-21_2026-12-27.md"
    assert "- Turns: 2, users: 1, tokens: 40" in text
    assert "- Failure reasons: model: 1" in text
    assert "- Models: m: 1" in text
    assert 'wow_rank {"limit": 10}' in text
    assert "      # not a header\n      second line" in text
    assert "too early" not in text and "too late" not in text
    # The failed turn is listed twice: among the problems and among all turns.
    assert text.count("failed (model)") == 2
    assert text.count("show the top") == 1
    assert list(path.parent.iterdir()) == [path]


def test_an_empty_week() -> None:
    text = render_report(WEEK, [])

    assert "- Turns: 0, users: 0, tokens: 0" in text
    assert "- Results: none" in text
    assert text.endswith("## All turns\n\nNone.\n")


async def test_only_a_question_can_have_a_failure(session: AsyncSession) -> None:
    conversation = await _conversation(session)
    answer = await service.add_message(session, conversation, MessageRole.ASSISTANT, "no")

    with pytest.raises(IntegrityError):
        await service.mark_failed(session, answer, FailureReason.DATA)
