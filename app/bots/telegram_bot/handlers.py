"""Telegram glue: commands and buttons, answered with replies.py.

`build_router` gets everything it needs as arguments (the API client, the reply store), so tests
can plug in fakes.
"""

import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from http import HTTPStatus

from aiogram import Bot, F, Router
from aiogram.enums import ChatAction, ChatType
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, ErrorEvent, Message
from aiogram.utils.chat_action import ChatActionSender
from pydantic import SecretStr

from app.bots.common.constants import ALL_GUILDS_WORD, FOREVER_MAX_TIER_OPTION, GUILDS_MAX_LIMIT
from app.bots.telegram_bot.answers import build_reply
from app.bots.telegram_bot.args import (
    ArgumentError,
    choice_option,
    int_option,
    parse_arguments,
    text_option,
)
from app.bots.telegram_bot.constants import (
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
    ASSISTANT_HELP,
    ASSISTANT_NOTICE,
    ASSISTANT_START,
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
from app.clients.api import ApiClient, ApiError
from app.clients.orchestrator import OrchestratorClient, OrchestratorError
from app.modules.auth.constants import DISPLAY_NAME_MAX_LENGTH
from app.modules.wow.constants import UWF_MAX_SEASON
from app.modules.wow.game_versions import DEFAULT_VERSION, GameVersion
from app.orchestrator.constants import MAX_PROMPT_CHARS

logger = logging.getLogger(__name__)

API_DOWN = "Could not get the data. Please try again later."
BUTTONS_EXPIRED = "These buttons have expired. Run the command again."
BUTTONS_NOT_YOURS = "These buttons belong to the person who ran the command."
FREE_TEXT_UNSUPPORTED = "I only understand commands for now. See /help."
UNKNOWN_COMMAND = "Unknown command. See /help."
ASSISTANT_DOWN = "The assistant is unavailable right now. Commands still work, see /help."
TOO_LONG = f"The message is too long: at most {MAX_PROMPT_CHARS} characters."

# Answers of the service whose sentence is written for the user. Others (a wrong secret, a
# request it cannot read) are our own fault.
_STATUSES_FOR_THE_USER = frozenset(
    {
        HTTPStatus.FORBIDDEN,
        HTTPStatus.TOO_MANY_REQUESTS,
        HTTPStatus.BAD_GATEWAY,
        HTTPStatus.SERVICE_UNAVAILABLE,
    }
)


@dataclass(frozen=True)
class Assistant:
    """Where free text goes: the service and the secret of this bot."""

    client: OrchestratorClient
    secret: SecretStr


# Shown under an argument error.
_USAGE_GUILDS = "/guilds version=forever tier=1, or /guilds raid=<name>"
_USAGE_UWF = "/uwf view=champions"
_USAGE_RANK = "/rank class=mage spec=frost role=dps guilds=Some Guild,none"
_USAGE_TOURNAMENT = "/tournament format=4"


async def _guilds(api: ApiClient, text: str | None) -> Reply:
    options = parse_arguments(text, ("version", "raid", "tier"))
    tier = None
    if "tier" in options:
        tier = int_option(options, "tier", default=1, minimum=1, maximum=FOREVER_MAX_TIER_OPTION)
    return await guilds_reply(
        api,
        version=choice_option(
            options,
            "version",
            choices=[version.value for version in GameVersion],
            default=DEFAULT_VERSION.value,
        ),
        raid=text_option(options, "raid", max_length=NAME_OPTION_MAX_LENGTH),
        tier=tier,
        limit=GUILDS_MAX_LIMIT,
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
    options = parse_arguments(text, ("guilds", "class", "spec", "role"))
    return await rank_reply(
        api,
        guilds=text_option(options, "guilds", max_length=GUILDS_TEXT_MAX_LENGTH) or ALL_GUILDS_WORD,
        class_name=text_option(options, "class", max_length=NAME_OPTION_MAX_LENGTH),
        spec=text_option(options, "spec", max_length=SPEC_OPTION_MAX_LENGTH),
        role=choice_option(options, "role", choices=RANK_ROLES, default="all"),
    )


async def _tournament(api: ApiClient, text: str | None) -> Reply:
    options = parse_arguments(text, ("format",))
    chosen = choice_option(options, "format", choices=tuple(TOURNAMENT_FORMATS), default="3")
    return await tournament_reply(api, tournament_format=TOURNAMENT_FORMATS[chosen])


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
    await _send(message, store, reply)


async def _send(message: Message, store: ReplyStore, reply: Reply) -> None:
    if reply.separate:
        for text in render_separate(reply):
            await message.answer(text)
        return
    if reply.page_count == 1:
        await message.answer(render_page(reply, 0))
        return
    owner_id = message.from_user.id if message.from_user else message.chat.id
    reply_id = store.add(reply, owner_id)
    await message.answer(
        render_page(reply, 0), reply_markup=page_keyboard(reply_id, 0, reply.page_count)
    )


async def _ask_assistant(
    message: Message, bot: Bot, store: ReplyStore, assistant: Assistant
) -> None:
    text = (message.text or "").strip()
    user = message.from_user
    if user is None or not text:
        await message.answer(FREE_TEXT_UNSUPPORTED)
        return
    if len(text) > MAX_PROMPT_CHARS:
        await message.answer(TOO_LONG)
        return
    try:
        # A turn can take much longer than one "typing" lasts: the sender repeats it.
        async with ChatActionSender.typing(bot=bot, chat_id=message.chat.id):
            response = await assistant.client.bot_chat(
                assistant.secret.get_secret_value(),
                text,
                external_user_id=str(user.id),
                chat_id=str(message.chat.id),
                display_name=user.full_name[:DISPLAY_NAME_MAX_LENGTH],
            )
    except OrchestratorError as error:
        if error.status_code in _STATUSES_FOR_THE_USER and error.detail:
            await message.answer(esc(error.detail))
            return
        logger.error("The assistant failed: %s", error)
        await message.answer(ASSISTANT_DOWN)
        return
    await _send(message, store, build_reply(response))
    if response.show_notice:
        await message.answer(ASSISTANT_NOTICE)


def build_router(api: ApiClient, store: ReplyStore, assistant: Assistant | None = None) -> Router:
    """Without `assistant` free text only gets a hint."""
    router = Router()
    start_text = START_TEXT if assistant is None else f"{START_TEXT}\n\n{ASSISTANT_START}"
    help_text = HELP_TEXT if assistant is None else f"{HELP_TEXT}\n\n{ASSISTANT_HELP}"

    @router.message(Command("start"))
    async def start(message: Message) -> None:
        await message.answer(start_text)

    @router.message(Command("help"))
    async def help_command(message: Message) -> None:
        await message.answer(help_text)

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
        total = stored.reply.page_count
        page = target_page(callback_data.action, stored.page, total)
        if callback_data.action == "noop":  # the page counter: nothing to change
            await callback.answer()
            return
        text = None
        if stored.reply.load_page is not None:
            try:
                text = await stored.reply.load_page(page)
            except ApiError:
                logger.exception("API request failed")
                await callback.answer(API_DOWN, show_alert=True)
                return
        stored.page = page
        with contextlib.suppress(TelegramBadRequest):  # "message is not modified"
            await message.edit_text(
                render_page(stored.reply, stored.page, text),
                reply_markup=page_keyboard(callback_data.reply_id, stored.page, total),
            )
        await callback.answer()

    # Last on purpose: commands above win. Free text in a private chat goes to the assistant.
    # Groups are ignored: the bot is not chatty there.
    @router.message(F.chat.type == ChatType.PRIVATE, F.text)
    async def free_text(message: Message, bot: Bot) -> None:
        if (message.text or "").startswith("/"):
            await message.answer(UNKNOWN_COMMAND)
        elif assistant is None:
            await message.answer(FREE_TEXT_UNSUPPORTED)
        else:
            await _ask_assistant(message, bot, store, assistant)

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
