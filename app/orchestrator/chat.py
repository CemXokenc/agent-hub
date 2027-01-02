"""Use cases of the orchestrator: log in, log out, one turn of the chat. They commit."""

import dataclasses
import logging
from typing import Any

from pydantic_ai import Agent
from pydantic_ai.exceptions import FallbackExceptionGroup, ModelAPIError, ModelHTTPError
from pydantic_ai.messages import ModelMessage
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.api import ApiClient, ApiError
from app.modules.assistant import service as messages
from app.modules.assistant.constants import AnswerKind, Channel, FailureReason, MessageRole
from app.modules.auth import service as auth
from app.modules.auth.constants import IdentityProvider
from app.orchestrator.agent import TextReply, ToolCall, TurnResult, run_turn
from app.orchestrator.constants import (
    BOT_CONVERSATION_IDLE,
    DAY_LIMIT,
    HISTORY_MESSAGES_FETCHED,
    MINUTE_LIMIT,
)
from app.orchestrator.history import build_history, tool_summary
from app.orchestrator.modules import wow_data
from app.orchestrator.schemas import BotChatResponse, ChatResponse

logger = logging.getLogger(__name__)

MINUTE_LIMIT_REACHED = "Too many messages. Wait a minute and try again."
DAY_LIMIT_REACHED = "You have reached your limit for today. Slash commands of the bots still work."
MODEL_QUOTA_USED_UP = (
    "The shared model limit is used up. Try again later. "
    "This request was not counted, and slash commands of the bots still work."
)
MODEL_UNAVAILABLE = "The assistant is unavailable right now. Try again later."
DATA_UNAVAILABLE = "The data is unavailable right now. Try again later."
CONVERSATION_NOT_FOUND = "Conversation not found."
BLOCKED = "You cannot use the assistant. Slash commands still work."


class ChatError(Exception):
    """A turn that cannot be answered; the message is for the user."""


class ConversationNotFoundError(ChatError):
    pass


class BlockedError(ChatError):
    pass


class LimitError(ChatError):
    """A limit of the user or of every model."""


class QuotaError(LimitError):
    """Every model refused: the shared quota, not the user's fault."""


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
    # The day limit skips the turns no model could take; the minute limit counts everything.
    for (seconds, allowed), counted_only, sentence in (
        (DAY_LIMIT, True, DAY_LIMIT_REACHED),
        (MINUTE_LIMIT, False, MINUTE_LIMIT_REACHED),
    ):
        count = await messages.count_questions(session, user_id, seconds, counted_only=counted_only)
        if count >= allowed:
            raise LimitError(sentence)


def _model_failure(error: ModelAPIError | FallbackExceptionGroup) -> ChatError:
    errors = error.exceptions if isinstance(error, FallbackExceptionGroup) else (error,)
    if all(isinstance(item, ModelHTTPError) and item.status_code == 429 for item in errors):
        return QuotaError(MODEL_QUOTA_USED_UP)
    return UnavailableError(MODEL_UNAVAILABLE)


async def _reply(
    api: ApiClient, result: TurnResult, conversation_id: int
) -> tuple[ChatResponse, str, str | None]:
    """The response, and the text and the detail of the answer to store."""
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
            # Not in tool_name: the history would replay it as a call that was shown.
            return response, error.detail, tool_summary(name, args)
        response = ChatResponse(
            conversation_id=conversation_id, kind="tool", tool=name, args=args, data=data
        )
        return response, tool_summary(name, args), None
    if isinstance(outcome, TextReply):
        text, kind, detail = outcome.text, "text", None
    else:
        text, kind, detail = outcome.reason, "rejected", outcome.detail or None
    return ChatResponse(conversation_id=conversation_id, kind=kind, text=text), text, detail


async def _admit(session: AsyncSession, user_id: int, is_admin: bool) -> None:
    """Raises LimitError. The row of the user stays locked until the commit of the question."""
    # The lock makes "count, then insert" safe against parallel requests of one user.
    await auth.lock_user(session, user_id)
    if not is_admin:
        await _check_limits(session, user_id)


async def _answer_turn(
    session: AsyncSession,
    agent: Agent[Channel, Any],
    api: ApiClient,
    conversation_id: int,
    text: str,
    channel: Channel,
) -> ChatResponse:
    """Store the question, ask the model, store the answer. Raises ChatError.

    The question is committed BEFORE the model is called: it counts against the limits even if
    the turn fails, and no database connection is held while we wait for the model.
    """
    history: list[ModelMessage] = build_history(
        await messages.recent_messages(session, conversation_id, HISTORY_MESSAGES_FETCHED)
    )
    question_id = await messages.add_message(session, conversation_id, MessageRole.USER, text)
    await session.commit()

    try:
        result = await run_turn(agent, text, history, channel=channel)
    except (ModelAPIError, FallbackExceptionGroup) as error:
        logger.warning("No model answered: %r", error)
        failure = _model_failure(error)
        quota = isinstance(failure, QuotaError)
        reason = FailureReason.QUOTA if quota else FailureReason.MODEL
        await messages.mark_failed(session, question_id, reason, counted=not quota)
        await session.commit()
        raise failure from error

    try:
        response, answer, detail = await _reply(api, result, conversation_id)
    except DataError:
        await messages.mark_failed(session, question_id, FailureReason.DATA)
        await session.commit()
        raise
    await messages.add_message(
        session,
        conversation_id,
        MessageRole.ASSISTANT,
        answer,
        tool_name=response.tool,
        tool_args=response.args,
        model=result.model,
        tokens=result.input_tokens + result.output_tokens,
        kind=AnswerKind(response.kind),
        detail=detail,
    )
    await session.commit()
    return response


async def take_turn(
    session: AsyncSession,
    agent: Agent[Channel, Any],
    api: ApiClient,
    *,
    user_id: int,
    is_admin: bool,
    text: str,
    conversation_id: int | None,
) -> ChatResponse:
    """A turn of the web chat. Raises ChatError."""
    await _admit(session, user_id, is_admin)
    if conversation_id is None:
        conversation_id = await messages.create_conversation(session, user_id, Channel.WEB)
    elif not await messages.owns_conversation(session, conversation_id, user_id, Channel.WEB):
        raise ConversationNotFoundError(CONVERSATION_NOT_FOUND)
    return await _answer_turn(session, agent, api, conversation_id, text, Channel.WEB)


async def take_bot_turn(
    session: AsyncSession,
    agent: Agent[Channel, Any],
    api: ApiClient,
    *,
    channel: Channel,
    external_user_id: str,
    chat_id: str,
    display_name: str,
    text: str,
) -> BotChatResponse:
    """A turn of a messenger chat. Raises ChatError. The text of a blocked user is not stored."""
    user = await auth.get_or_create_identity_user(
        session, IdentityProvider(channel.value), external_user_id, display_name
    )
    if not user.is_active:
        raise BlockedError(BLOCKED)
    await _admit(session, user.id, user.is_admin)
    conversation_id = await messages.find_chat_conversation(
        session, user.id, channel, chat_id, BOT_CONVERSATION_IDLE
    )
    if conversation_id is None:
        conversation_id = await messages.create_conversation(session, user.id, channel, chat_id)
    show_notice = not await messages.has_answers(session, user.id)
    response = await _answer_turn(session, agent, api, conversation_id, text, channel)
    return BotChatResponse(**response.model_dump(), show_notice=show_notice)
