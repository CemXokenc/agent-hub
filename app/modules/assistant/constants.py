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


class AnswerKind(StrEnum):
    """How a turn was answered: the `kind` of the chat response."""

    TOOL = "tool"
    TEXT = "text"  # the model's own words
    REJECTED = "rejected"  # our sentence: the call could not be used


# Turns printed by scripts/review_chats.py.
REVIEW_DEFAULT_LIMIT = 30

# Lengths of the columns.
KIND_MAX_LENGTH = 16
CHANNEL_MAX_LENGTH = 16
ROLE_MAX_LENGTH = 16
TOOL_NAME_MAX_LENGTH = 64
EXTERNAL_CHAT_ID_MAX_LENGTH = 21  # a 64-bit number, negative for a Telegram group
MODEL_NAME_MAX_LENGTH = 100
