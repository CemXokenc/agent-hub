"""HTTP endpoints of the orchestrator (thin: everything happens in chat.py)."""

import secrets
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import SecretStr
from pydantic_ai import Agent

from app.clients.api import ApiClient
from app.core.database import DbSession
from app.modules.assistant.constants import Channel
from app.modules.auth import service as auth
from app.orchestrator import chat
from app.orchestrator.schemas import (
    BotChatRequest,
    BotChatResponse,
    ChatRequest,
    ChatResponse,
    LoginRequest,
    LoginResponse,
)

router = APIRouter()

# auto_error=False: we answer 401 ourselves, the same way for a missing and a wrong token.
bearer = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]

_STATUS_OF: dict[type[chat.ChatError], int] = {
    chat.BlockedError: status.HTTP_403_FORBIDDEN,
    chat.ConversationNotFoundError: status.HTTP_404_NOT_FOUND,
    chat.LimitError: status.HTTP_429_TOO_MANY_REQUESTS,
    chat.QuotaError: status.HTTP_429_TOO_MANY_REQUESTS,
    chat.UnavailableError: status.HTTP_503_SERVICE_UNAVAILABLE,
    chat.DataError: status.HTTP_502_BAD_GATEWAY,
}


def get_agent(request: Request) -> Agent[Channel, Any]:
    agent: Agent[Channel, Any] = request.app.state.agent
    return agent


def get_api(request: Request) -> ApiClient:
    api: ApiClient = request.app.state.api
    return api


def get_bot_secrets(request: Request) -> dict[Channel, SecretStr]:
    bot_secrets: dict[Channel, SecretStr] = request.app.state.bot_secrets
    return bot_secrets


def get_bot_channel(
    credentials: Credentials,
    bot_secrets: Annotated[dict[Channel, SecretStr], Depends(get_bot_secrets)],
) -> Channel:
    if credentials is not None:
        given = credentials.credentials.encode()
        for channel, secret in bot_secrets.items():
            # Constant time: the answer must not tell how much of a guess was right.
            if secrets.compare_digest(given, secret.get_secret_value().encode()):
                return channel
    raise _unauthorized("Unknown bot.")


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.post("/login")
async def login(body: LoginRequest, db: DbSession) -> LoginResponse:
    token = await chat.log_in(db, body.code)
    if token is None:
        raise _unauthorized("The code is wrong, used or expired.")
    return LoginResponse(token=token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(db: DbSession, credentials: Credentials) -> None:
    """Always succeeds: a token that is not valid is already logged out."""
    if credentials is not None:
        await chat.log_out(db, credentials.credentials)


@router.post("/chat")
async def post_chat(
    body: ChatRequest,
    db: DbSession,
    credentials: Credentials,
    agent: Annotated[Agent[Channel, Any], Depends(get_agent)],
    api: Annotated[ApiClient, Depends(get_api)],
) -> ChatResponse:
    user = await auth.find_session_user(db, credentials.credentials) if credentials else None
    if user is None:
        raise _unauthorized("Log in again.")
    try:
        return await chat.take_turn(
            db,
            agent,
            api,
            user_id=user.id,
            is_admin=user.is_admin,
            text=body.message,
            conversation_id=body.conversation_id,
        )
    except chat.ChatError as error:
        raise HTTPException(status_code=_STATUS_OF[type(error)], detail=str(error)) from error


@router.post("/bot/chat")
async def post_bot_chat(
    body: BotChatRequest,
    db: DbSession,
    channel: Annotated[Channel, Depends(get_bot_channel)],
    agent: Annotated[Agent[Channel, Any], Depends(get_agent)],
    api: Annotated[ApiClient, Depends(get_api)],
) -> BotChatResponse:
    try:
        return await chat.take_bot_turn(
            db,
            agent,
            api,
            channel=channel,
            external_user_id=body.external_user_id,
            chat_id=body.chat_id,
            display_name=body.display_name,
            text=body.message,
        )
    except chat.ChatError as error:
        raise HTTPException(status_code=_STATUS_OF[type(error)], detail=str(error)) from error
