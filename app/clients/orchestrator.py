"""Client of the assistant service (app.orchestrator). Used by the website and the bots."""

from typing import Any

import httpx
from pydantic import ValidationError

from app.clients.constants import BOT_CHAT_PATH, CHAT_PATH, LOGIN_PATH, LOGOUT_PATH
from app.orchestrator.schemas import BotChatResponse, ChatResponse, LoginResponse


class OrchestratorError(Exception):
    """The service is unreachable or refused the request.

    `status_code` is set when the service did answer; `detail` is its sentence for the user.
    """

    def __init__(
        self, message: str, *, status_code: int | None = None, detail: str | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.detail = detail


def _detail_of(response: httpx.Response) -> str | None:
    """The `detail` of an error answer, when it is a sentence (not a list of field errors)."""
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):  # the body is not JSON, or not an object
        return None
    return detail if isinstance(detail, str) else None


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class OrchestratorClient:
    def __init__(self, client: httpx.AsyncClient) -> None:
        # The client is passed in (with base_url set), so tests can fake the transport.
        self._client = client

    async def _post(
        self, path: str, *, body: dict[str, Any] | None = None, token: str | None = None
    ) -> httpx.Response:
        # No retries: a repeated /chat would be counted against the limits twice.
        try:
            response = await self._client.post(
                path, json=body, headers=_bearer(token) if token else None
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as error:  # must come before httpx.HTTPError
            raise OrchestratorError(
                f"POST {path} failed with {error.response.status_code}",
                status_code=error.response.status_code,
                detail=_detail_of(error.response),
            ) from error
        except (httpx.HTTPError, UnicodeEncodeError) as error:  # a non-ASCII token in a header
            raise OrchestratorError(f"POST {path} failed: {type(error).__name__}") from error
        return response

    async def login(self, code: str) -> str:
        """A session token for a one-time code."""
        response = await self._post(LOGIN_PATH, body={"code": code})
        try:
            return LoginResponse.model_validate_json(response.content).token
        except ValidationError:
            # Without the cause: the answer may hold a token.
            raise OrchestratorError(f"Unexpected response format of {LOGIN_PATH}") from None

    async def logout(self, token: str) -> None:
        await self._post(LOGOUT_PATH, token=token)

    async def chat(self, token: str, message: str, conversation_id: int | None) -> ChatResponse:
        body = {"message": message, "conversation_id": conversation_id}
        response = await self._post(CHAT_PATH, body=body, token=token)
        try:
            return ChatResponse.model_validate_json(response.content)
        except ValidationError as error:
            raise OrchestratorError(f"Unexpected response format of {CHAT_PATH}") from error

    async def bot_chat(
        self,
        secret: str,
        message: str,
        *,
        external_user_id: str,
        chat_id: str,
        display_name: str,
    ) -> BotChatResponse:
        """A turn of a messenger chat. `secret` is the bot's own: it tells the channel."""
        body = {
            "message": message,
            "external_user_id": external_user_id,
            "chat_id": chat_id,
            "display_name": display_name,
        }
        response = await self._post(BOT_CHAT_PATH, body=body, token=secret)
        try:
            return BotChatResponse.model_validate_json(response.content)
        except ValidationError as error:
            raise OrchestratorError(f"Unexpected response format of {BOT_CHAT_PATH}") from error
