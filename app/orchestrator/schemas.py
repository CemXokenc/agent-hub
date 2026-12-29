"""Shapes of the orchestrator's HTTP API."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.modules.assistant.constants import EXTERNAL_CHAT_ID_MAX_LENGTH
from app.modules.auth.constants import DISPLAY_NAME_MAX_LENGTH, EXTERNAL_ID_MAX_LENGTH
from app.orchestrator.constants import LOGIN_CODE_MAX_LENGTH, MAX_PROMPT_CHARS

_MAX_DB_INTEGER = 2**31 - 1


class LoginRequest(BaseModel):
    code: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=LOGIN_CODE_MAX_LENGTH),
    ]


class LoginResponse(BaseModel):
    token: str


Prompt = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_PROMPT_CHARS)
]


class ChatRequest(BaseModel):
    message: Prompt
    conversation_id: int | None = Field(default=None, ge=1, le=_MAX_DB_INTEGER)


class ChatResponse(BaseModel):
    conversation_id: int
    kind: Literal["tool", "text", "rejected"]
    text: str | None = None  # for "text" and "rejected"
    tool: str | None = None  # for "tool": its name, arguments and data
    args: dict[str, Any] | None = None
    data: Any = None


class BotChatRequest(BaseModel):
    """What a bot knows about a message. The channel comes from its secret, never from here."""

    message: Prompt
    external_user_id: Annotated[
        str, StringConstraints(pattern=r"^[0-9]+$", max_length=EXTERNAL_ID_MAX_LENGTH)
    ]
    chat_id: Annotated[
        str, StringConstraints(pattern=r"^-?[0-9]+$", max_length=EXTERNAL_CHAT_ID_MAX_LENGTH)
    ]
    display_name: Annotated[str, StringConstraints(max_length=DISPLAY_NAME_MAX_LENGTH)] = ""


class BotChatResponse(ChatResponse):
    show_notice: bool  # no answer yet: the bot adds its notice about the models and storage
