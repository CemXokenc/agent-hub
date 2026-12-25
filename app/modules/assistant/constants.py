"""Constants of the assistant module."""

from enum import StrEnum


class Channel(StrEnum):
    """Where a conversation happens."""

    WEB = "web"
    DISCORD = "discord"
    TELEGRAM = "telegram"


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


# Lengths of the columns.
CHANNEL_MAX_LENGTH = 16
ROLE_MAX_LENGTH = 16
TOOL_NAME_MAX_LENGTH = 64
MODEL_NAME_MAX_LENGTH = 100
