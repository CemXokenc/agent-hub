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

from app.bots.telegram_bot.config import BotSettings
from app.bots.telegram_bot.constants import BOT_COMMANDS
from app.bots.telegram_bot.handlers import Assistant, build_router
from app.bots.telegram_bot.pagination import ReplyStore
from app.clients.api import ApiClient
from app.clients.constants import API_TIMEOUT_SECONDS, ORCHESTRATOR_TIMEOUT_SECONDS
from app.clients.orchestrator import OrchestratorClient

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


def create_dispatcher(
    api: ApiClient, store: ReplyStore, assistant: Assistant | None = None
) -> Dispatcher:
    dispatcher = Dispatcher()
    dispatcher.include_router(build_router(api, store, assistant))
    return dispatcher


async def set_command_menu(bot: Bot) -> None:
    """Tell Telegram which commands exist (the menu behind the "/" button)."""
    await bot.set_my_commands(
        [BotCommand(command=name, description=text) for name, text in BOT_COMMANDS]
    )


async def run(settings: BotSettings) -> None:
    bot = create_bot(settings.telegram_token.get_secret_value())
    http_client = httpx.AsyncClient(base_url=settings.api_url, timeout=API_TIMEOUT_SECONDS)
    assistant_client: httpx.AsyncClient | None = None
    assistant: Assistant | None = None
    if settings.orchestrator_url and settings.assistant_secret:
        assistant_client = httpx.AsyncClient(
            base_url=settings.orchestrator_url, timeout=ORCHESTRATOR_TIMEOUT_SECONDS
        )
        assistant = Assistant(OrchestratorClient(assistant_client), settings.assistant_secret)
    logger.info("Free text goes to the assistant: %s", "yes" if assistant else "no")
    dispatcher = create_dispatcher(ApiClient(http_client), ReplyStore(), assistant)
    try:
        await set_command_menu(bot)
        logger.info("Telegram bot started")
        # Only what the bot handles; updates that arrived while it was off are processed.
        await dispatcher.start_polling(bot, allowed_updates=["message", "callback_query"])
    finally:
        await http_client.aclose()
        if assistant_client is not None:
            await assistant_client.aclose()
        await bot.session.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    asyncio.run(run(BotSettings()))


if __name__ == "__main__":
    main()
