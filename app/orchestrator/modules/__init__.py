"""What a module gives to the agent. The system prompt is assembled from these descriptions."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any


class ToolArgumentError(Exception):
    """The model chose a tool but its arguments make no sense; the message is for the user."""


@dataclass(frozen=True)
class AssistantModule:
    name: str
    description: str
    # Every tool only checks its arguments and returns a request; nothing is executed here.
    tools: tuple[Callable[..., Any], ...]
    # Tool name -> arguments the model is told it must give. The tool itself still accepts a
    # call without them: a wrong list is better than no answer, there are no retries.
    required_args: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
