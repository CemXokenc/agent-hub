from dataclasses import dataclass

from pydantic_ai.messages import ModelMessage

from app.orchestrator.constants import HISTORY_TURNS
from app.orchestrator.history import build_history


@dataclass
class Stored:
    role: str
    content: str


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
