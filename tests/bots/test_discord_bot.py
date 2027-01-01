"""Discord glue without connecting to Discord: commands, page buttons, role requests."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import discord
import httpx
import pytest

from app.bots.discord_bot.bot import Bot, spec_choices
from app.bots.discord_bot.config import BotSettings
from app.bots.discord_bot.constants import API_DOWN, ROLE_REQUEST_TEXT, RULES_URL
from app.bots.discord_bot.pagination import Paginator, build_embed
from app.bots.discord_bot.replies import Reply
from app.bots.discord_bot.roles import RoleAnswer, role_request_answer
from app.clients.api import ApiError
from tests.web.helpers import forever_progress


def make_bot(status: int = 200) -> Bot:
    bot = Bot(BotSettings(discord_token="test", _env_file=None))
    # Replace the transport of the already created client: no real API is involved.
    empty_ranking = {
        "raid": {"slug": "raid", "name": "The Raid", "is_current": True},
        "total": 0,
        "updated_at": None,
        "entries": [],
    }
    bot.http_client._transport = httpx.MockTransport(
        lambda _: httpx.Response(status, json=empty_ranking)
    )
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

    assert names == ["guilds", "help", "rank", "tournament", "uwf"]
    interaction.response.defer.assert_awaited_once()
    sent: Any = interaction.followup.send.await_args
    if failed:
        assert sent.args == (API_DOWN,)
    else:
        assert sent.kwargs["embed"].title == "Guilds · The Raid"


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
    assert role_request_answer(ROLE_REQUEST_TEXT, "💬-флудилка", roles, nickname) is expected
    assert role_request_answer(ROLE_REQUEST_TEXT, "raids", roles, nickname) is None
    assert role_request_answer("привіт", "флудилка", roles, nickname) is None


@pytest.mark.parametrize(
    "content",
    [
        ROLE_REQUEST_TEXT.upper(),  # case does not matter
        ROLE_REQUEST_TEXT.removesuffix("🙂"),  # neither does the emoji
        ROLE_REQUEST_TEXT.replace("@Counselor ,", "@Counselor,"),  # nor the space before the comma
        f"  {ROLE_REQUEST_TEXT.replace(' ', '  ')}\n",  # nor extra spaces and line breaks
    ],
)
def test_role_request_ignores_case_spaces_and_the_emoji(content: str) -> None:
    assert role_request_answer(content, "флудилка", set(), "Thrall") is RoleAnswer.SEND_RULES


@pytest.mark.parametrize(
    "content",
    [
        "Привіт, видайте мені роль члена гільдії!",  # only a fragment of the request
        f"Привіт! {ROLE_REQUEST_TEXT}",  # something added before it
        f"{ROLE_REQUEST_TEXT} Дякую",  # something added after it
        ROLE_REQUEST_TEXT.replace("@Counselor", "@Someone"),  # another mention
        "",
    ],
)
def test_role_request_must_be_the_whole_message(content: str) -> None:
    assert role_request_answer(content, "флудилка", set(), "Thrall") is None


async def test_a_wrong_role_request_gets_the_rules() -> None:
    bot = make_bot()
    message = MagicMock()
    message.author = MagicMock(spec=discord.Member, bot=False, roles=[], display_name="Thrall")
    message.type = discord.MessageType.default
    message.clean_content = ROLE_REQUEST_TEXT
    message.channel.name = "флудилка"
    message.add_reaction = AsyncMock()
    message.reply = AsyncMock()
    try:
        await bot.on_message(message)
    finally:
        await bot.close()

    message.add_reaction.assert_awaited_once_with("⛔")
    assert message.reply.await_args.args == (RULES_URL,)


@pytest.mark.parametrize(("pages", "has_edges"), [(3, False), (4, True), (10, True)])
async def test_first_and_last_buttons_appear_from_four_pages(pages: int, has_edges: bool) -> None:
    view = Paginator(Reply("Title", tuple(str(n) for n in range(pages))), owner_id=1)
    labels = [item.label for item in view.children if isinstance(item, discord.ui.Button)]

    assert labels == (["⏮", "◀", "▶", "⏭"] if has_edges else ["◀", "▶"])


async def test_first_and_last_buttons_jump_to_the_ends() -> None:
    view = Paginator(Reply("Title", tuple(str(n) for n in range(6))), owner_id=1)
    author = MagicMock()
    author.response.edit_message = AsyncMock()

    assert view.first.disabled and view.previous.disabled
    await view.last.callback(author)
    assert view.page == 5
    assert view.last.disabled and view.next.disabled and not view.first.disabled
    await view.first.callback(author)
    assert view.page == 0


def test_spec_suggestions_follow_the_chosen_class() -> None:
    assert [c.value for c in spec_choices("death knight", "")] == ["Blood", "Frost", "Unholy"]
    assert [c.value for c in spec_choices("Mage", "FR")] == ["Frost"]
    assert spec_choices(None, "") == []
    assert spec_choices("Jedi", "") == []


async def test_rank_and_tournament_options_are_named_for_the_user() -> None:
    bot = make_bot()
    try:
        rank: Any = bot.tree.get_command("rank")
        tournament: Any = bot.tree.get_command("tournament")
        rank_options = {option.display_name: option for option in rank.parameters}
        tournament_options = {option.display_name: option for option in tournament.parameters}
    finally:
        await bot.close()

    assert list(rank_options) == ["guilds", "class", "spec", "role"]
    assert len(rank_options["class"].choices) == 13
    assert [c.name for c in tournament_options["format"].choices] == [
        "Tank / Healer / DPS",
        "Tank / Healer / Melee DPS / Ranged DPS",
    ]
    assert rank_options["spec"].autocomplete
    assert rank_options["guilds"].autocomplete


async def test_raid_suggestions_name_the_newest_raid_first() -> None:
    raids = [
        {"slug": "old-raid", "name": "Old Raid", "is_current": False},
        {"slug": "new-raid", "name": "New Raid", "is_current": True},
    ]
    bot = make_bot()
    bot.http_client._transport = httpx.MockTransport(lambda _: httpx.Response(200, json=raids))
    try:
        command: Any = bot.tree.get_command("guilds")
        autocomplete = command._params["raid"].autocomplete
        everything = await autocomplete(MagicMock(), "")
        filtered = await autocomplete(MagicMock(), "old")
    finally:
        await bot.close()

    assert [(c.name, c.value) for c in everything] == [
        ("New Raid", "new-raid"),
        ("Old Raid", "old-raid"),
    ]
    assert [c.value for c in filtered] == ["old-raid"]


@pytest.mark.parametrize(("status", "expected"), [(200, ["Alpha, none", "Alpha, Beta"]), (500, [])])
async def test_guild_suggestions_of_rank(status: int, expected: list[str]) -> None:
    guild = {
        "id": 1,
        "region": "eu",
        "realm_slug": "tarren-mill",
        "realm_name": "Tarren Mill",
        "name": "Beta",
        "game_version": "retail",
        "is_tracked": True,
        "last_synced_at": None,
        "created_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-01T00:00:00Z",
    }
    ranking = {
        "raid": {"slug": "raid", "name": "The Raid", "is_current": True},
        "total": 0,
        "updated_at": None,
        "entries": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        body: object = [guild] if request.url.path.endswith("/guilds") else ranking
        return httpx.Response(status, json=body)

    bot = make_bot()
    bot.http_client._transport = httpx.MockTransport(handler)
    try:
        command: Any = bot.tree.get_command("rank")
        autocomplete = command._params["guilds"].autocomplete
        choices = await autocomplete(MagicMock(), "Alpha, ")
    finally:
        await bot.close()

    assert [c.value for c in choices] == expected
    assert [c.name for c in choices] == expected


async def test_guilds_shows_everybody_by_default() -> None:
    asked: list[httpx.QueryParams] = []
    empty = {
        "raid": {"slug": "raid", "name": "The Raid", "is_current": True},
        "total": 0,
        "updated_at": None,
        "entries": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.params)
        return httpx.Response(200, json=empty)

    bot = make_bot()
    bot.http_client._transport = httpx.MockTransport(handler)
    interaction = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    try:
        command: Any = bot.tree.get_command("guilds")
        await command.callback(interaction)
    finally:
        await bot.close()

    assert asked[0]["limit"] == "200"  # the most the API gives: pages are made by the bot


def test_footer_puts_the_page_number_before_the_first_summary_line() -> None:
    reply = Reply("Title", ("one", "two"), "season\ngold\nsilver")

    assert build_embed(reply, 0).footer.text == "Page 1/2 · season\ngold\nsilver"


@pytest.mark.parametrize("api_is_down", [False, True])
async def test_the_paginator_loads_a_page_on_a_click(api_is_down: bool) -> None:
    async def load_page(index: int) -> str:
        if api_is_down:
            raise ApiError("boom")
        return f"page {index}"

    reply = Reply("T", ("page 0",), load_page=load_page, total_pages=5)
    view = Paginator(reply, owner_id=1)
    interaction = AsyncMock()

    await view.last.callback(interaction)

    interaction.response.defer.assert_awaited_once()
    if api_is_down:
        assert view.page == 0
        interaction.followup.send.assert_awaited_once_with(API_DOWN, ephemeral=True)
        interaction.edit_original_response.assert_not_awaited()
    else:
        assert view.page == 4
        embed = interaction.edit_original_response.await_args.kwargs["embed"]
        assert (embed.description, embed.footer.text) == ("page 4", "Page 5/5")


async def test_guilds_version_forever_has_no_raid_suggestions() -> None:
    bot = make_bot()
    interaction = MagicMock()
    interaction.namespace.version = "forever"
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json=forever_progress())

    bot.http_client._transport = httpx.MockTransport(handler)
    try:
        command: Any = bot.tree.get_command("guilds")
        suggestions = await command._params["raid"].autocomplete(interaction, "")
        await command.callback(interaction, version="forever")
    finally:
        await bot.close()

    assert suggestions == []
    assert paths == ["/forever/progress"]
