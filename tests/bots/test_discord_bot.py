"""Discord glue without connecting to Discord: commands, page buttons, role requests."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import discord
import httpx
import pytest

from app.bots.discord_bot.bot import API_DOWN, Bot
from app.bots.discord_bot.config import BotSettings
from app.bots.discord_bot.pagination import Paginator
from app.bots.discord_bot.replies import RULES_URL, Reply
from app.bots.discord_bot.roles import TRIGGER, RoleAnswer, role_request_answer


def make_bot(status: int = 200) -> Bot:
    bot = Bot(BotSettings(discord_token="test", _env_file=None))
    # Replace the transport of the already created client: no real API is involved.
    bot.http_client._transport = httpx.MockTransport(lambda _: httpx.Response(status, json=[]))
    bot.http_client._mounts = {}  # ignore proxy variables of the machine
    return bot


@pytest.mark.parametrize(("status", "failed"), [(200, False), (500, True)])
async def test_a_command_answers_with_an_embed_or_an_apology(status: int, failed: bool) -> None:
    bot = make_bot(status)
    interaction = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    try:
        command: Any = bot.tree.get_command("guilds")
        await command.callback(interaction)
        names = sorted(command.name for command in bot.tree.get_commands())
    finally:
        await bot.close()

    assert names == ["about_us", "guilds", "help", "rules", "uwf"]
    interaction.response.defer.assert_awaited_once()
    sent: Any = interaction.followup.send.await_args
    if failed:
        assert sent.args == (API_DOWN,)
    else:
        assert sent.kwargs["embed"].title == "Tracked guilds"


async def test_buttons_switch_pages_only_for_the_author() -> None:
    view = Paginator(Reply("Title", ("one", "two")), owner_id=1)
    author, stranger = MagicMock(), MagicMock()
    author.user.id, stranger.user.id = 1, 2
    author.response.edit_message = AsyncMock()
    stranger.response.send_message = AsyncMock()

    assert view.previous.disabled and not view.next.disabled
    await view.next.callback(author)

    embed = author.response.edit_message.await_args.kwargs["embed"]
    assert embed.description == "two"
    assert embed.footer.text == "Page 2/2"
    assert view.next.disabled and not view.previous.disabled
    assert await view.interaction_check(author)
    assert not await view.interaction_check(stranger)


@pytest.mark.parametrize(
    ("roles", "nickname", "expected"),
    [
        ({"guild member"}, "Thrall", RoleAnswer.ALREADY_MEMBER),
        (set(), "Thrall | Ivan", RoleAnswer.SEND_RULES),
        ({"Guest"}, "Thrall", RoleAnswer.SEND_RULES),
        ({"Guest"}, "Thrall (Ivan)", None),
    ],
)
def test_role_requests(roles: set[str], nickname: str, expected: RoleAnswer | None) -> None:
    content = f"Привіт, {TRIGGER.upper()}!"

    assert role_request_answer(content, "💬-флудилка", roles, nickname) is expected
    assert role_request_answer(content, "raids", roles, nickname) is None
    assert role_request_answer("привіт", "флудилка", roles, nickname) is None


async def test_a_wrong_role_request_gets_the_rules() -> None:
    bot = make_bot()
    message = MagicMock()
    message.author = MagicMock(spec=discord.Member, bot=False, roles=[], display_name="Thrall")
    message.content = TRIGGER
    message.channel.name = "флудилка"
    message.add_reaction = AsyncMock()
    message.reply = AsyncMock()
    try:
        await bot.on_message(message)
    finally:
        await bot.close()

    message.add_reaction.assert_awaited_once_with("⛔")
    assert message.reply.await_args.args == (RULES_URL,)
