"""Use cases of the orchestrator: log in, log out, one turn of the chat. They commit."""

import dataclasses
import json
import logging
from typing import Any

from pydantic_ai import Agent
from pydantic_ai.exceptions import FallbackExceptionGroup, ModelAPIError, ModelHTTPError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.api import ApiClient, ApiError
from app.modules.assistant import service as messages
from app.modules.assistant.constants import Channel, MessageRole
from app.modules.auth import service as auth
from app.orchestrator.agent import TextReply, ToolCall, TurnResult, run_turn
from app.orchestrator.constants import DAY_LIMIT, HISTORY_MESSAGES_FETCHED, MINUTE_LIMIT
from app.orchestrator.history import build_history
from app.orchestrator.modules import wow_data
from app.orchestrator.schemas import ChatResponse

logger = logging.getLogger(__name__)

MINUTE_LIMIT_REACHED = "Too many messages. Wait a minute and try again."
DAY_LIMIT_REACHED = "You have reached your limit for today. Slash commands of the bots still work."
MODEL_QUOTA_USED_UP = "The model limit is used up. Try again later."
MODEL_UNAVAILABLE = "The assistant is unavailable right now. Try again later."
DATA_UNAVAILABLE = "The data is unavailable right now. Try again later."
CONVERSATION_NOT_FOUND = "Conversation not found."


class ChatError(Exception):
    """A turn that cannot be answered; the message is for the user."""


class ConversationNotFoundError(ChatError):
    pass


class LimitError(ChatError):
    """A limit of the user or of every model."""


class UnavailableError(ChatError):
    """No model answered."""


class DataError(ChatError):
    """Our REST API did not give the data."""


async def log_in(session: AsyncSession, code: str) -> str | None:
    """A session token for a login code, or None when the code cannot be used."""
    user_id = await auth.use_login_code(session, code)
    if user_id is None:
        return None
    token = await auth.create_web_session(session, user_id)
    await session.commit()
    return token


async def log_out(session: AsyncSession, token: str) -> None:
    await auth.revoke_web_session(session, token)
    await session.commit()


async def _check_limits(session: AsyncSession, user_id: int) -> None:
    for (seconds, allowed), sentence in (
        (DAY_LIMIT, DAY_LIMIT_REACHED),
        (MINUTE_LIMIT, MINUTE_LIMIT_REACHED),
    ):
        if await messages.count_questions(session, user_id, seconds) >= allowed:
            raise LimitError(sentence)


def _model_failure(error: ModelAPIError | FallbackExceptionGroup) -> ChatError:
    errors = error.exceptions if isinstance(error, FallbackExceptionGroup) else (error,)
    if all(isinstance(item, ModelHTTPError) and item.status_code == 429 for item in errors):
        return LimitError(MODEL_QUOTA_USED_UP)
    return UnavailableError(MODEL_UNAVAILABLE)


def _summary(tool_name: str, args: dict[str, Any]) -> str:
    """What the model will read about this turn later: the call, without any data."""
    given = {key: value for key, value in args.items() if value not in (None, False, (), [])}
    return f"(Shown to the user: {tool_name} {json.dumps(given, ensure_ascii=False)})"


async def _reply(
    api: ApiClient, result: TurnResult, conversation_id: int
) -> tuple[ChatResponse, str]:
    """The response and the text of the answer to store."""
    outcome = result.outcome
    if isinstance(outcome, ToolCall):
        name = wow_data.TOOL_NAMES[type(outcome.request)]
        args = dataclasses.asdict(outcome.request)
        try:
            data = await wow_data.fetch(api, outcome.request)
        except ApiError as error:
            if error.detail is None:  # not a sentence of the API for the user
                logger.warning("The API failed: %s", error)
                raise DataError(DATA_UNAVAILABLE) from error
            response = ChatResponse(
                conversation_id=conversation_id, kind="rejected", text=error.detail
            )
            return response, error.detail
        response = ChatResponse(
            conversation_id=conversation_id, kind="tool", tool=name, args=args, data=data
        )
        return response, _summary(name, args)
    if isinstance(outcome, TextReply):
        text, kind = outcome.text, "text"
    else:
        text, kind = outcome.reason, "rejected"
    return ChatResponse(conversation_id=conversation_id, kind=kind, text=text), text


async def take_turn(
    session: AsyncSession,
    agent: Agent[None, Any],
    api: ApiClient,
    *,
    user_id: int,
    is_admin: bool,
    text: str,
    conversation_id: int | None,
    channel: Channel = Channel.WEB,
) -> ChatResponse:
    """Raises ChatError.

    The question is committed BEFORE the model is called: it counts against the limits even if
    the turn fails, and no database connection is held while we wait for the model.
    """
    if not is_admin:
        # The lock makes "count, then insert" safe against parallel requests of one user.
        await auth.lock_user(session, user_id)
        await _check_limits(session, user_id)
    if conversation_id is None:
        conversation_id = await messages.create_conversation(session, user_id, channel)
    elif not await messages.owns_conversation(session, conversation_id, user_id, channel):
        raise ConversationNotFoundError(CONVERSATION_NOT_FOUND)
    history = build_history(
        await messages.recent_messages(session, conversation_id, HISTORY_MESSAGES_FETCHED)
    )
    await messages.add_message(session, conversation_id, MessageRole.USER, text)
    await session.commit()

    try:
        result = await run_turn(agent, text, history)
    except (ModelAPIError, FallbackExceptionGroup) as error:
        logger.warning("No model answered: %r", error)
        raise _model_failure(error) from error

    response, answer = await _reply(api, result, conversation_id)
    await messages.add_message(
        session,
        conversation_id,
        MessageRole.ASSISTANT,
        answer,
        tool_name=response.tool,
        tool_args=response.args,
        model=result.model,
        tokens=result.input_tokens + result.output_tokens,
    )
    await session.commit()
    return response
