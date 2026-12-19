"""Telegram glue: commands and buttons, answered with replies.py.

`build_router` gets everything it needs as arguments (the API client, the reply store), so tests
can plug in fakes.
"""

import contextlib
import logging
from collections.abc import Awaitable, Callable

from aiogram import Bot, F, Router
from aiogram.enums import ChatAction, ChatType
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, ErrorEvent, Message

from app.bots.common.api import ApiClient, ApiError
from app.bots.common.constants import ALL_GUILDS_WORD, GUILDS_MAX_LIMIT, RANK_DEFAULT_MIN_SCORE
from app.bots.telegram_bot.args import (
    ArgumentError,
    choice_option,
    int_option,
    parse_arguments,
    text_option,
)
from app.bots.telegram_bot.constants import (
    GUILDS_DEFAULT_LIMIT,
    GUILDS_TEXT_MAX_LENGTH,
    NAME_OPTION_MAX_LENGTH,
    SPEC_OPTION_MAX_LENGTH,
)
from app.bots.telegram_bot.pagination import (
    PageCallback,
    ReplyStore,
    page_keyboard,
    target_page,
)
from app.bots.telegram_bot.replies import (
    HELP_TEXT,
    RANK_ROLES,
    START_TEXT,
    TOURNAMENT_FORMATS,
    UWF_VIEWS,
    Reply,
    esc,
    guilds_reply,
    rank_reply,
    render_page,
    render_separate,
    tournament_reply,
    uwf_reply,
)
from app.modules.wow.constants import (
    MAX_SCORE_FILTER,
    RANKING_DEFAULT_LIMIT,
    RANKING_MAX_LIMIT,
    TOURNAMENT_DEFAULT_TOP,
    TOURNAMENT_MAX_TOP,
    UWF_MAX_SEASON,
)

logger = logging.getLogger(__name__)

API_DOWN = "Could not get the data. Please try again later."
BUTTONS_EXPIRED = "These buttons have expired. Run the command again."
BUTTONS_NOT_YOURS = "These buttons belong to the person who ran the command."
FREE_TEXT_UNSUPPORTED = "I only understand commands for now. See /help."
UNKNOWN_COMMAND = "Unknown command. See /help."

# Shown under an argument error.
_USAGE_GUILDS = "/guilds raid=<name> limit=10"
_USAGE_UWF = "/uwf view=champions"
_USAGE_RANK = "/rank top=10 class=mage spec=frost role=dps rio=2500 guilds=Some Guild,none"
_USAGE_TOURNAMENT = "/tournament top=10 format=4"


async def _guilds(api: ApiClient, text: str | None) -> Reply:
    options = parse_arguments(text, ("raid", "limit"))
    return await guilds_reply(
        api,
        raid=text_option(options, "raid", max_length=NAME_OPTION_MAX_LENGTH),
        limit=int_option(
            options, "limit", default=GUILDS_DEFAULT_LIMIT, minimum=1, maximum=GUILDS_MAX_LIMIT
        ),
    )


async def _uwf(api: ApiClient, text: str | None) -> Reply:
    options = parse_arguments(text, ("view", "expansion", "season"))
    season = None
    if "season" in options:
        season = int_option(options, "season", default=1, minimum=1, maximum=UWF_MAX_SEASON)
    return await uwf_reply(
        api,
        view=choice_option(options, "view", choices=UWF_VIEWS, default="results"),
        expansion=text_option(options, "expansion", max_length=NAME_OPTION_MAX_LENGTH),
        season=season,
    )


async def _rank(api: ApiClient, text: str | None) -> Reply:
    options = parse_arguments(text, ("top", "guilds", "class", "spec", "role", "rio"))
    return await rank_reply(
        api,
        top=int_option(
            options, "top", default=RANKING_DEFAULT_LIMIT, minimum=1, maximum=RANKING_MAX_LIMIT
        ),
        guilds=text_option(options, "guilds", max_length=GUILDS_TEXT_MAX_LENGTH) or ALL_GUILDS_WORD,
        class_name=text_option(options, "class", max_length=NAME_OPTION_MAX_LENGTH),
        spec=text_option(options, "spec", max_length=SPEC_OPTION_MAX_LENGTH),
        role=choice_option(options, "role", choices=RANK_ROLES, default="all"),
        min_score=int_option(
            options, "rio", default=RANK_DEFAULT_MIN_SCORE, minimum=0, maximum=MAX_SCORE_FILTER
        ),
    )


async def _tournament(api: ApiClient, text: str | None) -> Reply:
    options = parse_arguments(text, ("top", "format"))
    chosen = choice_option(options, "format", choices=tuple(TOURNAMENT_FORMATS), default="3")
    return await tournament_reply(
        api,
        top=int_option(
            options, "top", default=TOURNAMENT_DEFAULT_TOP, minimum=1, maximum=TOURNAMENT_MAX_TOP
        ),
        tournament_format=TOURNAMENT_FORMATS[chosen],
    )


async def _answer(
    message: Message,
    bot: Bot,
    store: ReplyStore,
    build: Callable[[], Awaitable[Reply]],
    usage: str,
) -> None:
    # Telegram has no "thinking..." like Discord: the typing indicator is the closest thing.
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    try:
        reply = await build()
    except ArgumentError as error:
        await message.answer(f"{esc(str(error))}\nExample: <code>{esc(usage)}</code>")
        return
    except ApiError:
        logger.exception("API request failed")
        await message.answer(API_DOWN)
        return
    if reply.separate:
        for text in render_separate(reply):
            await message.answer(text)
        return
    if len(reply.pages) == 1:
        await message.answer(render_page(reply, 0))
        return
    owner_id = message.from_user.id if message.from_user else message.chat.id
    reply_id = store.add(reply, owner_id)
    await message.answer(
        render_page(reply, 0), reply_markup=page_keyboard(reply_id, 0, len(reply.pages))
    )


def build_router(api: ApiClient, store: ReplyStore) -> Router:
    router = Router()

    @router.message(Command("start"))
    async def start(message: Message) -> None:
        await message.answer(START_TEXT)

    @router.message(Command("help"))
    async def help_command(message: Message) -> None:
        await message.answer(HELP_TEXT)

    @router.message(Command("guilds"))
    async def guilds(message: Message, command: CommandObject, bot: Bot) -> None:
        await _answer(message, bot, store, lambda: _guilds(api, command.args), _USAGE_GUILDS)

    @router.message(Command("uwf"))
    async def uwf(message: Message, command: CommandObject, bot: Bot) -> None:
        await _answer(message, bot, store, lambda: _uwf(api, command.args), _USAGE_UWF)

    @router.message(Command("rank"))
    async def rank(message: Message, command: CommandObject, bot: Bot) -> None:
        await _answer(message, bot, store, lambda: _rank(api, command.args), _USAGE_RANK)

    @router.message(Command("tournament"))
    async def tournament(message: Message, command: CommandObject, bot: Bot) -> None:
        await _answer(
            message, bot, store, lambda: _tournament(api, command.args), _USAGE_TOURNAMENT
        )

    @router.callback_query(PageCallback.filter())
    async def change_page(callback: CallbackQuery, callback_data: PageCallback) -> None:
        message = callback.message
        if not isinstance(message, Message):  # too old for the bot to edit it
            await callback.answer()
            return
        stored = store.get(callback_data.reply_id)
        if stored is None:
            await callback.answer(BUTTONS_EXPIRED, show_alert=True)
            with contextlib.suppress(TelegramAPIError):
                await message.edit_reply_markup(reply_markup=None)
            return
        if callback.from_user.id != stored.owner_id:
            await callback.answer(BUTTONS_NOT_YOURS)
            return
        total = len(stored.reply.pages)
        stored.page = target_page(callback_data.action, stored.page, total)
        with contextlib.suppress(TelegramBadRequest):  # "message is not modified"
            await message.edit_text(
                render_page(stored.reply, stored.page),
                reply_markup=page_keyboard(callback_data.reply_id, stored.page, total),
            )
        await callback.answer()

    # Last on purpose: commands above win. The seam for the orchestrator (a later stage): free
    # text in a private chat will be sent to it. Groups are ignored: the bot is not chatty there.
    @router.message(F.chat.type == ChatType.PRIVATE, F.text)
    async def free_text(message: Message) -> None:
        is_command = (message.text or "").startswith("/")
        await message.answer(UNKNOWN_COMMAND if is_command else FREE_TEXT_UNSUPPORTED)

    @router.errors()
    async def on_error(event: ErrorEvent) -> bool:
        """A bug must not leave the user without any answer."""
        logger.error("Update failed", exc_info=event.exception)
        update = event.update
        with contextlib.suppress(TelegramAPIError):
            if update.message is not None:
                await update.message.answer(API_DOWN)
            elif update.callback_query is not None:
                await update.callback_query.answer(API_DOWN, show_alert=True)
        return True

    return router
