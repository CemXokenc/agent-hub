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


class FailureReason(StrEnum):
    """Why a question got no answer."""

    QUOTA = "quota"  # every model answered 429
    MODEL = "model"  # no model answered for another reason
    DATA = "data"  # our REST API did not give the data


FAILED = "failed"  # a question without an answer: it is not a stored kind

# The weekly audit: the name of a report is its first and last day.
REPORT_NAME = "{first:%Y-%m-%d}_{last:%Y-%m-%d}.md"

# Turns printed by scripts/review_chats.py.
REVIEW_DEFAULT_LIMIT = 30

# Lengths of the columns.
KIND_MAX_LENGTH = 16
FAILURE_MAX_LENGTH = 16
CHANNEL_MAX_LENGTH = 16
ROLE_MAX_LENGTH = 16
TOOL_NAME_MAX_LENGTH = 64
EXTERNAL_CHAT_ID_MAX_LENGTH = 21  # a 64-bit number, negative for a Telegram group
MODEL_NAME_MAX_LENGTH = 100
