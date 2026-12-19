"""Decides how to answer a "give me the guild member role" message."""

import re
import unicodedata
from collections.abc import Collection
from enum import Enum, auto

from app.bots.discord_bot.constants import (
    CHANNEL_MARKER,
    GUEST_ROLE,
    MEMBER_ROLE,
    ROLE_REQUEST_TEXT,
)

# A correct nickname has the character name and the real name, e.g. "Thrall | Ivan".
_NICKNAME_SEPARATOR = re.compile(r"[|/(\[]")

# Symbols (emoji and their modifiers) and invisible format characters are not compared.
_IGNORED_CATEGORIES = frozenset({"So", "Sk", "Cf"})
_VARIATION_SELECTOR = "\ufe0f"
_SPACE_BEFORE_PUNCTUATION = re.compile(r"\s+([,.!?])")


def _normalize(text: str) -> str:
    """The text without what people vary by accident: case, spaces, the emoji at the end.

    The space before a comma is dropped too: picking a mention in Discord adds one, but a person
    may delete it.
    """
    kept = "".join(
        char
        for char in unicodedata.normalize("NFC", text)
        if unicodedata.category(char) not in _IGNORED_CATEGORIES and char != _VARIATION_SELECTOR
    )
    return _SPACE_BEFORE_PUNCTUATION.sub(r"\1", " ".join(kept.casefold().split()))


_EXPECTED_REQUEST = _normalize(ROLE_REQUEST_TEXT)


class RoleAnswer(Enum):
    ALREADY_MEMBER = auto()
    SEND_RULES = auto()


def role_request_answer(
    content: str, channel_name: str, role_names: Collection[str], display_name: str
) -> RoleAnswer | None:
    """None means "say nothing": not a request, or a correct one that officers handle.

    `content` is the text as people see it (message.clean_content: a mention reads "@Name"),
    and the WHOLE message has to be the request: a part of it is not enough.
    """
    if _normalize(content) != _EXPECTED_REQUEST or CHANNEL_MARKER not in channel_name.casefold():
        return None
    if MEMBER_ROLE in role_names:
        return RoleAnswer.ALREADY_MEMBER
    if GUEST_ROLE not in role_names or not _NICKNAME_SEPARATOR.search(display_name):
        return RoleAnswer.SEND_RULES
    return None
