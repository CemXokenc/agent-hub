from dataclasses import dataclass
from typing import Any

from pydantic_ai.messages import ModelMessage, TextPart, ToolCallPart, ToolReturnPart

from app.orchestrator.constants import HISTORY_TURNS
from app.orchestrator.history import TOOL_RESULT, build_history


@dataclass
class Stored:
    role: str
    content: str
    tool_name: str | None = None
    tool_args: dict[str, Any] | None = None


def texts(history: list[ModelMessage]) -> list[str]:
    return [str(part.content) for message in history for part in message.parts]  # type: ignore[union-attr]


def test_only_finished_turns_are_kept() -> None:
    stored = [
        Stored("user", "failed"),
        Stored("user", "question"),
        Stored("assistant", "answer"),
        Stored("user", "failed too"),
    ]

    assert texts(build_history(stored)) == ["question", "answer"]


def test_only_the_last_turns_are_kept() -> None:
    stored = [
        item
        for number in range(HISTORY_TURNS + 2)
        for item in (Stored("user", f"q{number}"), Stored("assistant", f"a{number}"))
    ]

    result = texts(build_history(stored))

    assert len(result) == HISTORY_TURNS * 2
    assert result[0] == "q2"


def test_a_tool_turn_is_replayed_as_the_call_without_data() -> None:
    args = {"class_names": ["Mage"], "guildless": True, "limit": None, "specs": []}
    stored = [Stored("user", "q"), Stored("assistant", "summary", "wow_rank", args)]

    _, response, result = build_history(stored)

    (text, call), (returned,) = response.parts, result.parts
    assert isinstance(text, TextPart) and text.content == ""
    assert isinstance(call, ToolCallPart) and isinstance(returned, ToolReturnPart)
    assert call.args == {"class_names": ["Mage"], "include_guildless": True, "answer": "list"}
    assert (returned.content, returned.tool_call_id) == (TOOL_RESULT, call.tool_call_id)


def test_an_old_ranking_call_is_replayed_with_the_required_answer() -> None:
    history = build_history(
        [
            Stored("user", "топ магів"),
            Stored("assistant", "...", "wow_rank", {"class_names": ["Mage"]}),
        ]
    )

    [call] = [part for item in history for part in item.parts if isinstance(part, ToolCallPart)]
    assert call.args == {"class_names": ["Mage"], "answer": "list"}
