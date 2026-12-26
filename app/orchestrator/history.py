"""Stored messages -> the history the model sees. Pure: no database here.

Only finished turns (a question and its answer). The answer of a tool turn is stored as a short
summary of the call, so the model never sees game data.
"""

import json
from collections.abc import Sequence
from typing import Any, Protocol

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


def tool_summary(tool_name: str, args: dict[str, Any]) -> str:
    """What the model will read about a tool turn later: the call, without any data."""
    given = {key: value for key, value in args.items() if value not in (None, False, (), [])}
    return f"(Shown to the user: {tool_name} {json.dumps(given, ensure_ascii=False)})"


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
