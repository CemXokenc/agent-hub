"""Decides how to answer a "give me the guild member role" message."""

import re
from collections.abc import Collection
from enum import Enum, auto

from app.bots.discord_bot.constants import CHANNEL_MARKER, GUEST_ROLE, MEMBER_ROLE, TRIGGER

# A correct nickname has the character name and the real name, e.g. "Thrall | Ivan".
_NICKNAME_SEPARATOR = re.compile(r"[|/(\[]")


class RoleAnswer(Enum):
    ALREADY_MEMBER = auto()
    SEND_RULES = auto()


def role_request_answer(
    content: str, channel_name: str, role_names: Collection[str], display_name: str
) -> RoleAnswer | None:
    """None means "say nothing": not a request, or a correct one that officers handle."""
    if TRIGGER not in content.casefold() or CHANNEL_MARKER not in channel_name.casefold():
        return None
    if MEMBER_ROLE in role_names:
        return RoleAnswer.ALREADY_MEMBER
    if GUEST_ROLE not in role_names or not _NICKNAME_SEPARATOR.search(display_name):
        return RoleAnswer.SEND_RULES
    return None
