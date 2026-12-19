"""Page buttons under a long answer.

callback_data holds at most 64 bytes, so the parameters of a command cannot travel in it. The
bot keeps the finished Reply in memory and the button carries only a short id. A reply is
forgotten REPLY_TTL_SECONDS after the last click (and after a restart): its buttons then answer
"run the command again".
"""

import secrets
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.bots.telegram_bot.constants import (
    FIRST_LABEL,
    FIRST_LAST_MIN_PAGES,
    LAST_LABEL,
    MAX_STORED_REPLIES,
    NEXT_LABEL,
    PREVIOUS_LABEL,
    REPLY_TTL_SECONDS,
)
from app.bots.telegram_bot.replies import Reply

PageAction = Literal["first", "prev", "next", "last", "noop"]


class PageCallback(CallbackData, prefix="pg"):
    reply_id: str
    action: PageAction


@dataclass
class StoredReply:
    reply: Reply
    owner_id: int  # only this user may use the buttons
    page: int = 0
    touched: float = 0.0


class ReplyStore:
    """The replies whose page buttons still work. Bounded, so it cannot grow forever."""

    def __init__(
        self,
        *,
        ttl_seconds: float = REPLY_TTL_SECONDS,
        max_items: int = MAX_STORED_REPLIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_seconds
        self._max_items = max_items
        self._clock = clock
        self._items: OrderedDict[str, StoredReply] = OrderedDict()

    def add(self, reply: Reply, owner_id: int) -> str:
        reply_id = secrets.token_urlsafe(6)
        self._items[reply_id] = StoredReply(reply, owner_id, touched=self._clock())
        while len(self._items) > self._max_items:
            self._items.popitem(last=False)  # the oldest one
        return reply_id

    def get(self, reply_id: str) -> StoredReply | None:
        """The stored reply, or None when it is unknown or expired. A click keeps it alive."""
        stored = self._items.get(reply_id)
        if stored is None:
            return None
        now = self._clock()
        if now - stored.touched > self._ttl:
            del self._items[reply_id]
            return None
        stored.touched = now
        self._items.move_to_end(reply_id)
        return stored


def target_page(action: PageAction, current: int, total: int) -> int:
    """The page a button leads to (never outside 0..total-1)."""
    last = total - 1
    match action:
        case "first":
            return 0
        case "prev":
            return max(current - 1, 0)
        case "next":
            return min(current + 1, last)
        case "last":
            return last
        case _:
            return current


def page_keyboard(reply_id: str, page: int, total: int) -> InlineKeyboardMarkup:
    """Only the buttons that lead somewhere, and the page number in the middle."""
    builder = InlineKeyboardBuilder()

    def button(label: str, action: PageAction) -> None:
        builder.button(text=label, callback_data=PageCallback(reply_id=reply_id, action=action))

    edges = total >= FIRST_LAST_MIN_PAGES
    if edges and page > 0:
        button(FIRST_LABEL, "first")
    if page > 0:
        button(PREVIOUS_LABEL, "prev")
    button(f"{page + 1}/{total}", "noop")
    if page < total - 1:
        button(NEXT_LABEL, "next")
    if edges and page < total - 1:
        button(LAST_LABEL, "last")
    builder.adjust(5)
    return builder.as_markup()
