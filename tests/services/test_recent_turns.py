"""The turns read for reviewing the assistant."""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assistant import service
from app.modules.assistant.constants import AnswerKind, Channel, MessageRole
from app.modules.auth.models import User
from scripts.review_chats import render


async def _conversation(session: AsyncSession, name: str) -> int:
    user = User(name=name)
    session.add(user)
    await session.flush()
    return await service.create_conversation(session, user.id, Channel.WEB)


async def test_questions_are_paired_with_the_answers_of_their_conversation(
    session: AsyncSession,
) -> None:
    first = await _conversation(session, "first")
    second = await _conversation(session, "second")
    ask, reply = MessageRole.USER, MessageRole.ASSISTANT
    await service.add_message(session, first, ask, "one")
    await service.add_message(session, second, ask, "two")
    await service.add_message(session, first, reply, "no", kind=AnswerKind.TEXT)
    await service.add_message(session, second, ask, "three")  # "two" was never answered
    await service.add_message(session, second, reply, "old call", tool_name="wow_rank")

    turns = await service.recent_turns(session, 10)

    assert [(turn.question, turn.answer, turn.kind) for turn in turns] == [
        ("one", "no", "text"),
        ("two", None, None),
        ("three", "old call", "tool"),  # stored before `kind` existed
    ]
    assert [turn.question for turn in await service.recent_turns(session, 2)] == ["two", "three"]
    text = await service.recent_turns(session, 10, [AnswerKind.TEXT])
    assert [turn.question for turn in text] == ["one"]
    mixed = await service.recent_turns(session, 10, [AnswerKind.TEXT], failed=True)
    assert [turn.question for turn in mixed] == ["one", "two"]


def test_a_turn_is_printed_with_its_detail() -> None:
    turn = service.Turn(
        asked_at=datetime(2026, 12, 27, 10, 5, tzinfo=UTC),
        user="friend",
        channel="web",
        question="топ",
        answer="Not found.",
        kind="rejected",
        tool_name=None,
        tool_args=None,
        model="m",
        detail="wow_rank {}",
    )

    assert render(turn) == (
        "2026-12-27 10:05 UTC | friend | web | rejected | m\n"
        "  Q: топ\n  A: Not found.\n  detail: wow_rank {}"
    )
