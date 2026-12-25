"""Stored messages -> the history the model sees. Pure: no database here.

Only finished turns (a question and its answer). The answer of a tool turn is stored as a short
summary of the call, so the model never sees game data.
"""

from collections.abc import Sequence
from typing import Protocol

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    UserPromptPart,
)

from app.modules.assistant.constants import MessageRole
from app.orchestrator.constants import HISTORY_TURNS


class StoredMessage(Protocol):
    @property
    def role(self) -> str: ...
    @property
    def content(self) -> str: ...


def build_history(messages: Sequence[StoredMessage]) -> list[ModelMessage]:
    """`messages` are ordered from the oldest."""
    turns: list[tuple[str, str]] = []
    question: str | None = None
    for message in messages:
        if message.role == MessageRole.USER:
            question = message.content
        elif question is not None:
            turns.append((question, message.content))
            question = None

    history: list[ModelMessage] = []
    for asked, answered in turns[-HISTORY_TURNS:]:
        history.append(ModelRequest(parts=[UserPromptPart(asked)]))
        history.append(ModelResponse(parts=[TextPart(answered)]))
    return history
