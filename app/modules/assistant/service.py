"""Stored conversations and messages. Does not commit (the caller owns the transaction)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.modules.assistant.constants import AnswerKind, Channel, FailureReason, MessageRole
from app.modules.assistant.models import Conversation, Message
from app.modules.auth.models import User


async def create_conversation(
    session: AsyncSession, user_id: int, channel: Channel, chat_id: str | None = None
) -> int:
    conversation = Conversation(user_id=user_id, channel=channel, external_chat_id=chat_id)
    session.add(conversation)
    await session.flush()
    return conversation.id


async def owns_conversation(
    session: AsyncSession, conversation_id: int, user_id: int, channel: Channel
) -> bool:
    found = await session.scalar(
        select(Conversation.id).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
            Conversation.channel == channel,
        )
    )
    return found is not None


async def find_chat_conversation(
    session: AsyncSession, user_id: int, channel: Channel, chat_id: str, idle: timedelta
) -> int | None:
    """The conversation of this user in this chat, unless it has been silent for `idle`."""
    newest = await session.scalar(
        select(Conversation.id)
        .where(
            Conversation.user_id == user_id,
            Conversation.channel == channel,
            Conversation.external_chat_id == chat_id,
        )
        .order_by(Conversation.id.desc())
        .limit(1)
    )
    if newest is None:
        return None
    recent = await session.scalar(
        select(Message.id)
        .where(Message.conversation_id == newest, Message.created_at > func.now() - idle)
        .limit(1)
    )
    return newest if recent is not None else None


async def has_answers(session: AsyncSession, user_id: int) -> bool:
    found = await session.scalar(
        select(Message.id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Conversation.user_id == user_id, Message.role == MessageRole.ASSISTANT)
        .limit(1)
    )
    return found is not None


async def add_message(
    session: AsyncSession,
    conversation_id: int,
    role: MessageRole,
    content: str,
    *,
    tool_name: str | None = None,
    tool_args: dict[str, Any] | None = None,
    model: str | None = None,
    tokens: int | None = None,
    kind: AnswerKind | None = None,
    detail: str | None = None,
) -> int:
    message = Message(
        conversation_id=conversation_id,
        role=role,
        content=content,
        tool_name=tool_name,
        tool_args=tool_args,
        model=model,
        tokens=tokens,
        kind=kind,
        detail=detail,
    )
    session.add(message)
    await session.flush()
    return message.id


async def mark_failed(
    session: AsyncSession, message_id: int, failure: FailureReason, *, counted: bool = True
) -> None:
    """Why the question got no answer, and whether it still counts against the day limit."""
    await session.execute(
        update(Message).where(Message.id == message_id).values(failure=failure, counted=counted)
    )


async def recent_messages(session: AsyncSession, conversation_id: int, limit: int) -> list[Message]:
    """The newest `limit` messages, oldest first."""
    newest = await session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.desc())
        .limit(limit)
    )
    return list(reversed(newest.all()))


async def count_questions(
    session: AsyncSession, user_id: int, seconds: int, *, counted_only: bool = False
) -> int:
    """How many messages the user sent in the last `seconds`, in all conversations."""
    query = (
        select(func.count(Message.id))
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Conversation.user_id == user_id,
            Message.role == MessageRole.USER,
            Message.created_at > func.now() - timedelta(seconds=seconds),
        )
    )
    if counted_only:
        query = query.where(Message.counted.is_(True))
    return await session.scalar(query) or 0


@dataclass(frozen=True)
class Turn:
    """A question and what came of it, for reviewing."""

    asked_at: datetime
    user: str
    channel: str
    question: str
    answer: str | None  # None: the turn failed (no model, no data)
    kind: str | None  # None: failed, or a text or rejected answer stored without a kind
    tool_name: str | None
    tool_args: dict[str, Any] | None
    model: str | None
    detail: str | None
    failure: str | None = None  # of a failed turn; None: unknown
    tokens: int | None = None


def _turns_query() -> tuple[Select[Message, Message, str, str], type[Message], type[Message]]:
    """Every question of all users with its answer, and the two sides of the pair.

    The answer of a question is the message that follows it in its conversation, if that is an
    assistant's.
    """
    ordered = select(
        Message.id,
        func.lead(Message.id)
        .over(partition_by=Message.conversation_id, order_by=Message.id)
        .label("next_id"),
    ).subquery()
    question = aliased(Message)
    answer = aliased(Message)
    query = (
        select(question, answer, User.name, Conversation.channel)
        .join(ordered, ordered.c.id == question.id)
        .join(Conversation, Conversation.id == question.conversation_id)
        .join(User, User.id == Conversation.user_id)
        .outerjoin(
            answer, and_(answer.id == ordered.c.next_id, answer.role == MessageRole.ASSISTANT)
        )
        .where(question.role == MessageRole.USER)
    )
    return query, question, answer


async def _load_turns(
    session: AsyncSession, query: Select[Message, Message, str, str]
) -> list[Turn]:
    turns = []
    for asked, answered, user, channel in (await session.execute(query)).all():
        turn = Turn(
            asked_at=asked.created_at,
            user=user,
            channel=channel,
            question=asked.content,
            answer=answered.content if answered else None,
            # Tool answers stored before the column are still known by their tool.
            kind=(answered.kind or (AnswerKind.TOOL if answered.tool_name else None))
            if answered
            else None,
            tool_name=answered.tool_name if answered else None,
            tool_args=answered.tool_args if answered else None,
            model=answered.model if answered else None,
            detail=answered.detail if answered else None,
            failure=asked.failure,
            tokens=answered.tokens if answered else None,
        )
        turns.append(turn)
    return turns


async def turns_between(session: AsyncSession, start: datetime, end: datetime) -> list[Turn]:
    """The turns asked from `start` (included) to `end` (excluded), oldest first."""
    query, question, _ = _turns_query()
    query = query.where(question.created_at >= start, question.created_at < end)
    return await _load_turns(session, query.order_by(question.id))


async def recent_turns(
    session: AsyncSession,
    limit: int,
    kinds: Sequence[AnswerKind] = (),
    failed: bool = False,
) -> list[Turn]:
    """The newest `limit` turns of all users, oldest first.

    With `kinds` or `failed`, only the turns that match any of them.
    """
    query, question, answer = _turns_query()
    query = query.order_by(question.id.desc()).limit(limit)
    wanted = [answer.kind.in_(kinds)] if kinds else []
    if failed:
        wanted.append(answer.id.is_(None))
    if wanted:
        query = query.where(or_(*wanted))
    return (await _load_turns(session, query))[::-1]
