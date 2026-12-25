"""Shapes of the orchestrator's HTTP API."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.orchestrator.constants import LOGIN_CODE_MAX_LENGTH, MAX_PROMPT_CHARS

_MAX_DB_INTEGER = 2**31 - 1


class LoginRequest(BaseModel):
    code: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=LOGIN_CODE_MAX_LENGTH),
    ]


class LoginResponse(BaseModel):
    token: str


class ChatRequest(BaseModel):
    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_PROMPT_CHARS)
    ]
    conversation_id: int | None = Field(default=None, ge=1, le=_MAX_DB_INTEGER)


class ChatResponse(BaseModel):
    conversation_id: int
    kind: Literal["tool", "text", "rejected"]
    text: str | None = None  # for "text" and "rejected"
    tool: str | None = None  # for "tool": its name, arguments and data
    args: dict[str, Any] | None = None
    data: Any = None
