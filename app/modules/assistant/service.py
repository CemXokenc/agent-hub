"""Stored conversations and messages. Does not commit (the caller owns the transaction)."""

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assistant.constants import Channel, MessageRole
from app.modules.assistant.models import Conversation, Message


async def create_conversation(session: AsyncSession, user_id: int, channel: Channel) -> int:
    conversation = Conversation(user_id=user_id, channel=channel)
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
) -> None:
    session.add(
        Message(
            conversation_id=conversation_id,
            role=role,
            content=content,
            tool_name=tool_name,
            tool_args=tool_args,
            model=model,
            tokens=tokens,
        )
    )
    await session.flush()


async def recent_messages(session: AsyncSession, conversation_id: int, limit: int) -> list[Message]:
    """The newest `limit` messages, oldest first."""
    newest = await session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.desc())
        .limit(limit)
    )
    return list(reversed(newest.all()))


async def count_questions(session: AsyncSession, user_id: int, seconds: int) -> int:
    """How many messages the user sent in the last `seconds`, in all conversations."""
    count = await session.scalar(
        select(func.count(Message.id))
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Conversation.user_id == user_id,
            Message.role == MessageRole.USER,
            Message.created_at > func.now() - timedelta(seconds=seconds),
        )
    )
    return count or 0
