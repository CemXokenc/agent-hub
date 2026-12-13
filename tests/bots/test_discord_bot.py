"""Discord glue: the command list and what is sent back, without connecting to Discord."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.bots.discord_bot.bot import API_DOWN, Bot
from app.bots.discord_bot.config import BotSettings


def make_bot(status: int) -> Bot:
    bot = Bot(BotSettings(discord_token="test", _env_file=None))
    # Replace the transport of the already created client: no real API is involved.
    bot.http_client._transport = httpx.MockTransport(lambda _: httpx.Response(status, json=[]))
    bot.http_client._mounts = {}  # ignore proxy variables of the machine
    return bot


async def run_guilds(bot: Bot) -> Any:
    interaction = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    command: Any = bot.tree.get_command("guilds")
    await command.callback(interaction, page=1)
    interaction.response.defer.assert_awaited_once()
    return interaction.followup.send.await_args


@pytest.mark.parametrize(("status", "failed"), [(200, False), (500, True)])
async def test_a_command_answers_with_an_embed_or_an_apology(status: int, failed: bool) -> None:
    bot = make_bot(status)
    try:
        sent = await run_guilds(bot)
        names = sorted(command.name for command in bot.tree.get_commands())
    finally:
        await bot.close()

    assert names == ["guilds", "help", "uwf"]
    if failed:
        assert sent.args == (API_DOWN,)
    else:
        assert sent.kwargs["embed"].title == "Гільдії"
