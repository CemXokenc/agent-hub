"""Value rules of the conversation tables."""

from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assistant.constants import Channel, MessageRole
from app.modules.assistant.models import Conversation, Message
from app.modules.auth.models import User


async def make_conversation(session: AsyncSession, channel: str = Channel.WEB) -> Conversation:
    user = User(name="friend")
    session.add(user)
    await session.flush()
    conversation = Conversation(user_id=user.id, channel=channel)
    session.add(conversation)
    await session.flush()
    return conversation


async def test_an_unknown_channel_is_refused(session: AsyncSession) -> None:
    with pytest.raises(IntegrityError):
        await make_conversation(session, "email")


@pytest.mark.parametrize(
    "values",
    [
        {"role": "system"},
        {"tool_args": {"top": 1}},
        {"tokens": -1},
        {"kind": "other"},
        {"role": MessageRole.USER, "kind": "text"},
    ],
)
async def test_the_database_rejects_a_wrong_message(
    session: AsyncSession, values: dict[str, Any]
) -> None:
    conversation = await make_conversation(session)
    values = {"role": MessageRole.ASSISTANT, "content": "text", **values}
    session.add(Message(conversation_id=conversation.id, **values))

    with pytest.raises(IntegrityError):
        await session.flush()


async def test_no_tool_arguments_is_sql_null_and_messages_go_with_the_user(
    session: AsyncSession,
) -> None:
    conversation = await make_conversation(session)
    session.add(
        Message(
            conversation_id=conversation.id,
            role=MessageRole.USER,
            content="text",
            tool_args=None,
        )
    )
    await session.commit()

    nulls = await session.scalar(text("SELECT count(*) FROM messages WHERE tool_args IS NULL"))
    await session.execute(text("DELETE FROM users"))

    assert nulls == 1
    assert await session.scalar(select(func.count()).select_from(Message)) == 0
