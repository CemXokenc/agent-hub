"""What a module gives to the agent. The system prompt is assembled from these descriptions."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


class ToolArgumentError(Exception):
    """The model chose a tool but its arguments make no sense; the message is for the user."""


@dataclass(frozen=True)
class AssistantModule:
    name: str
    description: str
    # Every tool only checks its arguments and returns a request; nothing is executed here.
    tools: tuple[Callable[..., Any], ...]
