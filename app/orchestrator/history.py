"""Stored messages -> the history the model sees. Pure: no database here.

Only finished turns (a question and its answer). A tool turn is replayed as the call the model
made, with a fixed result, so the model never sees game data.
"""

import json
from collections.abc import Sequence
from typing import Any, Protocol

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from app.modules.assistant.constants import MessageRole
from app.orchestrator.constants import HISTORY_TURNS, TOOL_RANK

TOOL_RESULT = "Shown to the user."
# A field of a request dataclass -> the argument of its tool, where the names differ.
_ARGUMENT_NAMES = {"guildless": "include_guildless"}


class StoredMessage(Protocol):
    @property
    def role(self) -> str: ...
    @property
    def content(self) -> str: ...
    @property
    def tool_name(self) -> str | None: ...
    @property
    def tool_args(self) -> dict[str, Any] | None: ...


def _given(args: dict[str, Any]) -> dict[str, Any]:
    """Without the arguments that were not set."""
    return {key: value for key, value in args.items() if value not in (None, False, (), [])}


def tool_summary(tool_name: str, args: dict[str, Any]) -> str:
    """The stored text of a tool turn: the call, without any data."""
    return f"(Shown to the user: {tool_name} {json.dumps(_given(args), ensure_ascii=False)})"


def tool_arguments(args: dict[str, Any]) -> dict[str, Any]:
    """The stored fields of a request as the arguments the model would send."""
    given = {_ARGUMENT_NAMES.get(key, key): value for key, value in _given(args).items()}
    # `wow_rank` takes `answer`, which is required: the replayed calls show it being given.
    given.pop("best_only", None)
    if "best_only" in args:
        given["answer"] = "winner" if args["best_only"] else "list"
    return given


def _answer(message: StoredMessage, call_id: str) -> list[ModelMessage]:
    if message.tool_name is None:
        return [ModelResponse(parts=[TextPart(message.content)])]
    arguments = tool_arguments(message.tool_args or {})
    if message.tool_name == TOOL_RANK:
        # Rows stored before `answer` existed: the model copies a replayed call, and the
        # provider refuses a call without a required argument.
        arguments.setdefault("answer", "list")
    call = ToolCallPart(message.tool_name, arguments, call_id)
    result = ToolReturnPart(message.tool_name, TOOL_RESULT, call_id)
    # The empty text makes the library send `content: ""`: Cloudflare refuses the whole request
    # over `content: null`.
    return [ModelResponse(parts=[TextPart(""), call]), ModelRequest(parts=[result])]


def build_history(messages: Sequence[StoredMessage]) -> list[ModelMessage]:
    """`messages` are ordered from the oldest."""
    turns: list[tuple[str, StoredMessage]] = []
    question: str | None = None
    for message in messages:
        if message.role == MessageRole.USER:
            question = message.content
        elif question is not None:
            turns.append((question, message))
            question = None

    history: list[ModelMessage] = []
    for number, (asked, answer) in enumerate(turns[-HISTORY_TURNS:]):
        history.append(ModelRequest(parts=[UserPromptPart(asked)]))
        history.extend(_answer(answer, f"call_{number}"))
    return history
