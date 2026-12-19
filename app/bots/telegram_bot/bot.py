"""Telegram bot: long polling.

Run the API first, then: uv run python -m app.bots.telegram_bot.bot
"""

import asyncio
import logging

import httpx
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.types import BotCommand

from app.bots.common.api import ApiClient
from app.bots.common.constants import API_TIMEOUT_SECONDS
from app.bots.telegram_bot.config import BotSettings
from app.bots.telegram_bot.constants import BOT_COMMANDS
from app.bots.telegram_bot.handlers import build_router
from app.bots.telegram_bot.pagination import ReplyStore

logger = logging.getLogger(__name__)


def create_bot(token: str, session: BaseSession | None = None) -> Bot:
    """`session` is for tests: a fake one keeps the bot away from the network."""
    return Bot(
        token=token,
        session=session,
        # Data shown by the bot is escaped, and the answers are HTML. Links stay plain: no
        # preview cards under every message.
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    )


def create_dispatcher(api: ApiClient, store: ReplyStore) -> Dispatcher:
    dispatcher = Dispatcher()
    dispatcher.include_router(build_router(api, store))
    return dispatcher


async def set_command_menu(bot: Bot) -> None:
    """Tell Telegram which commands exist (the menu behind the "/" button)."""
    await bot.set_my_commands(
        [BotCommand(command=name, description=text) for name, text in BOT_COMMANDS]
    )


async def run(settings: BotSettings) -> None:
    bot = create_bot(settings.telegram_token.get_secret_value())
    http_client = httpx.AsyncClient(base_url=settings.api_url, timeout=API_TIMEOUT_SECONDS)
    dispatcher = create_dispatcher(ApiClient(http_client), ReplyStore())
    try:
        await set_command_menu(bot)
        logger.info("Telegram bot started")
        # Only what the bot handles; updates that arrived while it was off are processed.
        await dispatcher.start_polling(bot, allowed_updates=["message", "callback_query"])
    finally:
        await http_client.aclose()
        await bot.session.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    asyncio.run(run(BotSettings()))


if __name__ == "__main__":
    main()
