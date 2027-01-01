"""Telegram glue without Telegram: updates go through the real dispatcher, the network is faked."""

from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any, cast

import httpx
import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.methods import (
    AnswerCallbackQuery,
    EditMessageReplyMarkup,
    EditMessageText,
    GetMe,
    SendChatAction,
    SendMessage,
    SetMyCommands,
)
from aiogram.methods.base import TelegramMethod, TelegramType
from aiogram.types import BotFullInfo, CallbackQuery, Chat, Message, Update, User

from app.bots.discord_bot.constants import ROLE_REQUEST_TEXT
from app.bots.telegram_bot.bot import create_bot, create_dispatcher, set_command_menu
from app.bots.telegram_bot.config import BotSettings
from app.bots.telegram_bot.handlers import (
    API_DOWN,
    BUTTONS_EXPIRED,
    BUTTONS_NOT_YOURS,
    FREE_TEXT_UNSUPPORTED,
    UNKNOWN_COMMAND,
)
from app.bots.telegram_bot.pagination import PageCallback, ReplyStore
from app.bots.telegram_bot.replies import HELP_TEXT, START_TEXT
from app.clients.api import ApiClient
from tests.bots.links import plain
from tests.web.helpers import forever_progress

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
BOT_USERNAME = "hub_bot"
RAID = {"slug": "raid", "name": "The Raid", "is_current": True}


def bot_info() -> BotFullInfo:
    """The answer of getMe; this version of aiogram requires all the capability flags."""
    flags = {
        name: False
        for name, field in BotFullInfo.model_fields.items()
        if field.is_required() and name not in ("id", "is_bot", "first_name")
    }
    me = {"id": 42, "is_bot": True, "first_name": "Hub", "username": BOT_USERNAME}
    return BotFullInfo.model_validate({**me, **flags})


class FakeSession(BaseSession):
    """Telegram without the network: remembers every call and answers with a ready object."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod[Any]] = []

    async def close(self) -> None:
        return None

    async def stream_content(  # pragma: no cover - the bot downloads nothing
        self,
        url: str,
        headers: dict[str, Any] | None = None,
        timeout: int = 30,  # noqa: ASYNC109 - the signature of the base class
        chunk_size: int = 65536,
        raise_for_status: bool = True,
    ) -> AsyncGenerator[bytes, None]:
        yield b""

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[TelegramType],
        timeout: int | None = None,  # noqa: ASYNC109 - the signature of the base class
    ) -> TelegramType:
        self.calls.append(method)
        result: Any = True
        if isinstance(method, GetMe):
            result = bot_info()
        elif isinstance(method, SendMessage | EditMessageText):
            result = Message(
                message_id=len(self.calls), date=NOW, chat=Chat(id=1, type="private"), text="x"
            )
        return cast(TelegramType, result)

    def of(self, kind: type[Any]) -> list[Any]:
        return [call for call in self.calls if isinstance(call, kind)]


class Harness:
    def __init__(self, handler: Any, store: ReplyStore | None = None) -> None:
        self.session = FakeSession()
        self.bot = create_bot("123456:TEST", session=self.session)
        transport = httpx.MockTransport(handler)
        api = ApiClient(httpx.AsyncClient(transport=transport, base_url="http://api"))
        self.store = store or ReplyStore()
        self.dispatcher: Dispatcher = create_dispatcher(api, self.store)

    async def send(self, text: str, *, user_id: int = 1, chat_type: str = "private") -> None:
        message = Message(
            message_id=1,
            date=NOW,
            chat=Chat(id=user_id, type=chat_type),
            from_user=User(id=user_id, is_bot=False, first_name="Thrall"),
            text=text,
        )
        await self.dispatcher.feed_update(self.bot, Update(update_id=1, message=message))

    async def press(self, data: PageCallback, *, user_id: int = 1) -> None:
        user = User(id=user_id, is_bot=False, first_name="Thrall")
        message = Message(message_id=5, date=NOW, chat=Chat(id=1, type="private"), text="x")
        query = CallbackQuery(
            id="q", from_user=user, chat_instance="c", message=message, data=data.pack()
        )
        await self.dispatcher.feed_update(self.bot, Update(update_id=2, callback_query=query))

    @property
    def texts(self) -> list[str]:
        return [call.text for call in self.session.of(SendMessage)]


def progress(guilds: int = 1) -> dict[str, Any]:
    row = {
        "guild_name": "Grim",
        "region": "eu",
        "realm_slug": "tarren-mill",
        "difficulty": "heroic",
        "bosses_killed": 3,
        "bosses_total": 9,
        "world_rank": 120,
        "pulls": 45,
        "best_percent": 12.5,
    }
    entries = [{**row, "guild_name": f"Guild {n}"} for n in range(guilds)]
    return {"raid": RAID, "total": guilds, "updated_at": None, "entries": entries}


def serving(body: Any, status: int = 200) -> Any:
    return lambda _: httpx.Response(status, json=body)


def keyboard_of(method: SendMessage) -> list[PageCallback]:
    markup: Any = method.reply_markup
    return [
        PageCallback.unpack(button.callback_data)
        for row in markup.inline_keyboard
        for button in row
        if button.callback_data
    ]


async def test_a_command_answers_with_html_and_shows_typing() -> None:
    harness = Harness(serving(progress()))

    await harness.send("/guilds")

    assert [type(call) for call in harness.session.calls if not isinstance(call, GetMe)] == [
        SendChatAction,
        SendMessage,
    ]
    [text] = harness.texts
    assert plain(text).startswith(
        "<b>Guilds · The Raid</b>\n\n1. <b>Guild 0</b>, Tarren Mill, 3/9 H"
    )
    assert harness.session.of(SendMessage)[0].reply_markup is None  # one page: no buttons


async def test_start_and_help() -> None:
    harness = Harness(serving({}))

    await harness.send("/start")
    await harness.send("/help")

    assert harness.texts == [START_TEXT, HELP_TEXT]


async def test_the_command_of_this_bot_works_in_a_group_and_the_one_of_another_bot_does_not() -> (
    None
):
    harness = Harness(serving(progress()))

    await harness.send(f"/guilds@{BOT_USERNAME}", chat_type="supergroup")
    await harness.send("/guilds@another_bot", chat_type="supergroup")

    assert len(harness.texts) == 1


async def test_an_unreachable_api_gets_an_apology() -> None:
    harness = Harness(serving({}, status=500))

    await harness.send("/guilds")

    assert harness.texts == [API_DOWN]


async def test_a_bug_still_gets_an_answer() -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise RuntimeError("boom")

    harness = Harness(broken)

    await harness.send("/guilds")

    assert harness.texts == [API_DOWN]


async def test_wrong_arguments_get_an_explanation_and_an_example_without_asking_the_api() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("the API must not be asked")

    harness = Harness(handler)

    await harness.send("/uwf season=abc")
    await harness.send("/rank color=red")
    await harness.send("/uwf view=pie")
    await harness.send("/tournament format=5")

    first, second, third, fourth = harness.texts
    assert first.startswith("'season' must be a whole number from 1 to ")
    assert "Example: <code>/uwf view=champions" in first
    assert second.startswith("Unknown option 'color'")
    assert third.startswith("'view' must be one of: results, champions, stats.")
    assert fourth.startswith("'format' must be one of: 3, 4, three_roles, four_roles.")


async def test_the_options_of_a_command_reach_the_api() -> None:
    seen: list[httpx.URL] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        return httpx.Response(200, json={"season": "s", "total": 0, "entries": [], "cutoffs": {}})

    harness = Harness(handler)

    await harness.send("/rank class=mage spec=frost role=DPS guilds=Some Guild,none")

    params = seen[0].params
    assert seen[0].path == "/characters/ranking"
    assert params.get_list("guild") == ["Some Guild"]
    assert (params["guildless"], params["limit"], params["offset"]) == ("true", "20", "0")
    assert (params["class_name"], params["spec"], params["role"]) == ("Mage", "frost", "dps")
    [text] = harness.texts
    assert text.startswith("<b>Mythic+ ranking</b>\n\nNothing found.")


async def test_a_long_answer_has_buttons_that_work_only_for_the_author() -> None:
    harness = Harness(serving(progress(guilds=45)))
    await harness.send("/guilds")

    [sent] = harness.session.of(SendMessage)
    [page, next_button] = keyboard_of(sent)
    assert page.action == "noop"
    assert next_button.action == "next"

    await harness.press(next_button, user_id=2)  # somebody else
    assert harness.session.of(EditMessageText) == []
    assert harness.session.of(AnswerCallbackQuery)[-1].text == BUTTONS_NOT_YOURS

    await harness.press(next_button)  # the author
    [edit] = harness.session.of(EditMessageText)
    assert "21. <b>Guild 20</b>" in plain(edit.text)
    assert [button.action for button in keyboard_of(edit)] == ["prev", "noop", "next"]


async def test_the_buttons_of_an_old_reply_say_so_and_disappear() -> None:
    clock = [0.0]
    store = ReplyStore(ttl_seconds=10, clock=lambda: clock[0])
    harness = Harness(serving(progress(guilds=45)), store)
    await harness.send("/guilds")
    [next_button] = [
        b for b in keyboard_of(harness.session.of(SendMessage)[0]) if b.action == "next"
    ]

    clock[0] = 11
    await harness.press(next_button)

    answer = harness.session.of(AnswerCallbackQuery)[-1]
    assert (answer.text, answer.show_alert) == (BUTTONS_EXPIRED, True)
    assert harness.session.of(EditMessageReplyMarkup)[-1].reply_markup is None
    assert harness.session.of(EditMessageText) == []


async def test_a_page_of_the_ranking_is_loaded_on_a_click() -> None:
    offsets: list[str] = []
    entry = {
        "name": "Aaa", "region": "eu", "realm_slug": "tarren-mill", "realm_name": "Tarren Mill",
        "class_name": "Mage", "active_spec": "Frost", "guild_name": None,
        "score": 3000, "score_all": 3000, "in_top_cutoff": False,
    }  # fmt: skip
    down = [False]

    def handler(request: httpx.Request) -> httpx.Response:
        if down[0]:
            return httpx.Response(500)
        offsets.append(request.url.params["offset"])
        body = {"season": "s", "total": 100, "entries": [entry], "cutoffs": {}}
        return httpx.Response(200, json=body)

    harness = Harness(handler)
    await harness.send("/rank")
    [sent] = harness.session.of(SendMessage)
    [_, next_button, last_button] = keyboard_of(sent)

    await harness.press(last_button)
    down[0] = True
    await harness.press(next_button)  # the API fails: the message stays as it was

    assert offsets == ["0", "80"]
    [edit] = harness.session.of(EditMessageText)
    assert "81. <b>Aaa</b>" in plain(edit.text)
    assert harness.session.of(AnswerCallbackQuery)[-1].text == API_DOWN


async def test_free_text_in_a_private_chat_gets_a_hint_and_in_a_group_nothing() -> None:
    harness = Harness(serving({}))

    await harness.send("hello")
    await harness.send("/rules")  # removed on purpose
    await harness.send(ROLE_REQUEST_TEXT, chat_type="supergroup")  # a Discord-only feature
    await harness.send("/nonsense", chat_type="supergroup")

    assert harness.texts == [FREE_TEXT_UNSUPPORTED, UNKNOWN_COMMAND]


async def test_the_command_menu_lists_the_commands() -> None:
    harness = Harness(serving({}))

    await set_command_menu(harness.bot)

    [call] = harness.session.of(SetMyCommands)
    assert [command.command for command in call.commands] == [
        "guilds",
        "rank",
        "tournament",
        "uwf",
        "help",
    ]


def test_settings_need_a_token_and_default_to_the_local_api() -> None:
    settings = BotSettings(telegram_token="123456:TEST", _env_file=None)

    assert settings.telegram_token.get_secret_value() == "123456:TEST"
    assert settings.api_url == "http://127.0.0.1:8000"
    with pytest.raises(ValueError, match="telegram_token"):
        BotSettings(_env_file=None)


async def test_guilds_version_forever_asks_for_the_forever_progress() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json=forever_progress())

    harness = Harness(handler)

    await harness.send("/guilds version=Forever")

    assert paths == ["/forever/progress"]
    assert "WoW Forever" in harness.texts[0]
