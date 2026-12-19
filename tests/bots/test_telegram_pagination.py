"""Page buttons of the Telegram bot: the reply store, the page math and the keyboard."""

import pytest

from app.bots.telegram_bot.pagination import (
    PageAction,
    PageCallback,
    ReplyStore,
    page_keyboard,
    target_page,
)
from app.bots.telegram_bot.replies import Reply

REPLY = Reply("Title", ("one", "two"))


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_a_stored_reply_is_found_by_its_id() -> None:
    store = ReplyStore()
    reply_id = store.add(REPLY, owner_id=7)

    stored = store.get(reply_id)

    assert stored is not None
    assert (stored.reply, stored.owner_id, stored.page) == (REPLY, 7, 0)
    assert store.get("unknown") is None


def test_a_reply_expires_after_the_ttl_but_a_click_keeps_it_alive() -> None:
    clock = Clock()
    store = ReplyStore(ttl_seconds=100, clock=clock)
    reply_id = store.add(REPLY, owner_id=1)

    clock.now = 90
    assert store.get(reply_id) is not None  # a click: the timer starts again
    clock.now = 180
    assert store.get(reply_id) is not None
    clock.now = 281
    assert store.get(reply_id) is None
    assert store.get(reply_id) is None  # and it stays forgotten


def test_the_store_is_bounded_and_forgets_the_oldest_reply() -> None:
    store = ReplyStore(max_items=2)
    first = store.add(REPLY, 1)
    second = store.add(REPLY, 1)
    third = store.add(REPLY, 1)

    assert store.get(first) is None
    assert store.get(second) is not None
    assert store.get(third) is not None


@pytest.mark.parametrize(
    ("action", "current", "expected"),
    [
        ("first", 3, 0),
        ("prev", 3, 2),
        ("prev", 0, 0),
        ("next", 3, 4),
        ("next", 4, 4),
        ("last", 1, 4),
        ("noop", 2, 2),
    ],
)
def test_target_page_stays_inside_the_pages(
    action: PageAction, current: int, expected: int
) -> None:
    assert target_page(action, current, total=5) == expected


def labels(page: int, total: int) -> list[str]:
    markup = page_keyboard("abc", page, total)
    return [button.text for row in markup.inline_keyboard for button in row]


@pytest.mark.parametrize(
    ("page", "total", "expected"),
    [
        (0, 2, ["1/2", "▶"]),
        (1, 2, ["◀", "2/2"]),
        (1, 3, ["◀", "2/3", "▶"]),  # no first/last buttons below 4 pages
        (0, 6, ["1/6", "▶", "⏭"]),
        (3, 6, ["⏮", "◀", "4/6", "▶", "⏭"]),
        (5, 6, ["⏮", "◀", "6/6"]),
    ],
)
def test_only_the_buttons_that_lead_somewhere_are_shown(
    page: int, total: int, expected: list[str]
) -> None:
    assert labels(page, total) == expected


def test_callback_data_fits_into_telegram_limit() -> None:
    store = ReplyStore()
    packed = PageCallback(reply_id=store.add(REPLY, 1), action="first").pack()

    assert len(packed.encode()) <= 64
    assert PageCallback.unpack(packed).action == "first"
