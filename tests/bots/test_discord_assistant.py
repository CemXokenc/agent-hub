"""Free text of the Discord bot: the assistant is faked, Discord too."""

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import discord
import httpx
import pytest

from app.bots.discord_bot.answers import UNREADABLE_ANSWER, build_reply
from app.bots.discord_bot.assistant import (
    ASSISTANT_DOWN,
    EMPTY_QUESTION,
    ROLE_REQUIRED,
    TOO_LONG,
)
from app.bots.discord_bot.bot import Bot
from app.bots.discord_bot.config import BotSettings
from app.bots.discord_bot.constants import MAX_TITLE
from app.bots.discord_bot.pagination import Paginator
from app.bots.discord_bot.replies import ASSISTANT_HELP, ASSISTANT_NOTICE, Reply
from app.clients.orchestrator import OrchestratorClient
from app.orchestrator.schemas import ChatResponse
from tests.bots.test_telegram_assistant import answer, kill, ranking
from tests.bots.test_telegram_bot import progress

SECRET = "d" * 32
BOT_ID = 999
ROLE_ID = 5


def make_bot(handler: Any, role_ids: str = str(ROLE_ID)) -> Bot:
    settings = BotSettings(
        discord_token="test",
        ORCHESTRATOR_URL="http://assistant",
        ORCHESTRATOR_DISCORD_BOT_SECRET=SECRET,
        discord_assistant_role_ids=role_ids,
        _env_file=None,
    )
    bot = Bot(settings)
    assert bot.assistant is not None
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://assistant")
    bot.assistant = type(bot.assistant)(OrchestratorClient(http), bot.assistant.secret)
    bot._connection.user = MagicMock(id=BOT_ID)
    return bot


def message(content: str, *, in_server: bool = False, roles: tuple[int, ...] = ()) -> MagicMock:
    result = MagicMock()
    result.type = discord.MessageType.default
    result.content = result.clean_content = content
    result.raw_mentions = [BOT_ID] if f"<@{BOT_ID}>" in content else []
    result.reply = AsyncMock()
    result.channel.send = AsyncMock()
    result.channel.id = 300
    result.channel.name = "general"
    if in_server:
        result.author = MagicMock(spec=discord.Member, bot=False, display_name="Thrall", id=77)
        result.author.roles = [MagicMock(id=role) for role in roles]
    else:
        result.guild = None
        result.author = MagicMock(bot=False, display_name="Thrall", id=77)
    return result


async def receive(incoming: MagicMock, handler: Any, role_ids: str = str(ROLE_ID)) -> None:
    bot = make_bot(handler, role_ids)
    try:
        await bot.on_message(incoming)
    finally:
        await bot.close()


def never(_: httpx.Request) -> httpx.Response:
    raise AssertionError("the assistant must not be asked")


@pytest.mark.parametrize(
    ("content", "in_server", "roles"),
    [("  топ магів  ", False, ()), (f"<@{BOT_ID}> топ магів", True, (1, ROLE_ID))],
)
async def test_a_question_is_sent_and_answered(
    content: str, in_server: bool, roles: tuple[int, ...]
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=answer(text="**hi**", show_notice=True))

    incoming = message(content, in_server=in_server, roles=roles)

    await receive(incoming, handler)

    [request] = seen
    assert request.headers["Authorization"] == f"Bearer {SECRET}"
    assert json.loads(request.content) == {
        "message": "топ магів",
        "external_user_id": "77",
        "chat_id": "300",
        "display_name": "Thrall",
    }
    assert incoming.reply.await_args.kwargs["embed"].description == "\\*\\*hi\\*\\*"
    incoming.channel.send.assert_awaited_once_with(ASSISTANT_NOTICE)


@pytest.mark.parametrize(
    ("content", "roles", "role_ids"),
    [
        ("топ магів", (ROLE_ID,), str(ROLE_ID)),  # no mention (also the ping of a reply)
        (f"<@{BOT_ID}> топ магів", (ROLE_ID,), ""),  # off on servers
    ],
)
async def test_the_bot_stays_silent(content: str, roles: tuple[int, ...], role_ids: str) -> None:
    incoming = message(content, in_server=True, roles=roles)

    await receive(incoming, never, role_ids)

    incoming.reply.assert_not_awaited()


@pytest.mark.parametrize(
    ("content", "roles", "expected"),
    [
        (f"<@{BOT_ID}> топ магів", (1,), ROLE_REQUIRED),
        (f"<@{BOT_ID}>", (ROLE_ID,), EMPTY_QUESTION),
        (f"<@{BOT_ID}> " + "x" * 501, (ROLE_ID,), TOO_LONG),
    ],
)
async def test_a_mention_that_is_not_asked(
    content: str, roles: tuple[int, ...], expected: str
) -> None:
    incoming = message(content, in_server=True, roles=roles)

    await receive(incoming, never)

    assert incoming.reply.await_args.args == (expected,)


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(429, json={"detail": "Wait a minute."}), "Wait a minute."),
        (httpx.Response(401, json={"detail": "Unknown bot."}), ASSISTANT_DOWN),
    ],
)
async def test_a_failed_turn_gets_one_sentence(response: httpx.Response, expected: str) -> None:
    incoming = message("hello")

    await receive(incoming, lambda _: response)

    assert incoming.reply.await_args.args == (expected,)


async def test_a_long_answer_has_page_buttons() -> None:
    body = answer(kind="tool", tool="wow_guilds", args={}, data=progress(guilds=45))
    incoming = message("гільдії")

    await receive(incoming, lambda _: httpx.Response(200, json=body))

    view = incoming.reply.await_args.kwargs["view"]
    assert isinstance(view, Paginator)
    assert view.owner_id == 77


async def test_help_tells_about_free_text() -> None:
    bot = make_bot(never)
    interaction = MagicMock()
    interaction.response.send_message = AsyncMock()
    try:
        command: Any = bot.tree.get_command("help")
        await command.callback(interaction)
    finally:
        await bot.close()

    embed = interaction.response.send_message.await_args.kwargs["embed"]
    assert embed.description.endswith(ASSISTANT_HELP)
    assert len(embed.description) <= 4096


def test_role_ids_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UAWOWRANKING_DISCORD_ASSISTANT_ROLE_IDS", "1, 2,")

    settings = BotSettings(discord_token="x", _env_file=None)

    assert settings.discord_assistant_role_ids == {1, 2}


def shown(tool: str, args: dict[str, Any], data: Any) -> Reply:
    return build_reply(
        ChatResponse(conversation_id=1, kind="tool", tool=tool, args=args, data=data)
    )


def test_every_tool_is_rendered() -> None:
    assert "3. **[Guild 2]" in shown("wow_guilds", {}, progress(guilds=5)).pages[0]
    assert "Aaa" in shown("wow_rank", {}, ranking("Aaa")).pages[0]
    assert "3500" in shown("wow_cutoffs", {}, ranking()).pages[0]
    [player] = ranking("Aaa")["entries"]
    tournament = {
        "season": "s",
        "guild_name": "Фортеця",
        "categories": [{"key": "dps", "entries": [player]}],
    }
    assert "1. Aaa" in shown("wow_tournament", {}, tournament).pages[0]
    for view in ("results", "champions", "stats"):
        assert "Alpha" in shown("wow_uwf", {"view": view}, [kill("Alpha", 1)]).pages[0]


def test_a_long_title_is_cut_and_a_broken_answer_says_so() -> None:
    names = [f"Guild number {number}" for number in range(40)]

    assert len(shown("wow_guilds", {"guilds": names}, progress(guilds=1)).title) <= MAX_TITLE
    assert shown("wow_rank", {}, {"nope": 1}).pages == (UNREADABLE_ANSWER,)


def test_a_similar_name_and_a_missing_one_are_said() -> None:
    args = {"character_names": ["Aaaa", "Zzzzz"]}

    summary = shown("wow_rank", args, ranking("Aaa", total=1)).summary

    assert summary is not None
    assert "Similar name, not exact: Aaa" in summary
    assert "Not in these results: Zzzzz" in summary


def test_equal_scores_are_all_winners() -> None:
    reply = shown("wow_rank", {"best_only": True}, ranking("Aaa", "Bbb", total=2))

    assert "Aaa" in reply.pages[0] and "Bbb" in reply.pages[0]


def test_the_realm_is_said_and_rank_is_not_offered_for_it() -> None:
    args = {"realms": ["tarren-mill"]}

    reply = shown("wow_rank", args, ranking("Aaa"))
    assert "realms: Tarren Mill" in reply.title
    assert "/rank" not in (reply.summary or "")
    assert "Check the realm name" in shown("wow_rank", args, ranking(total=0)).pages[0]
